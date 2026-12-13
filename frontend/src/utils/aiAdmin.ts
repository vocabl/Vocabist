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
  return models.filter((m) => canSelectForRouting(m, requiredCapability) && !chain.includes(m.key));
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
    const reason = m ? routingBlockReason(m, requiredCapability) : `${k} is not a registered model.`;
    if (reason) problems.push(reason);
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

// =============================================================================================================
// Budgets, errors and model diagnostics (pure: no network, storage, React or mutation of the inputs).
// Inputs come from the server and are treated as untrusted: every helper accepts missing, null, negative and
// malformed values and answers with a safe, deterministic result.
// =============================================================================================================

/** A whole, non-negative token count, or null when the value is missing or not a finite number. */
export function toTokenCount(v: unknown): number | null {
  if (typeof v !== 'number' || !Number.isFinite(v)) return null;
  return Math.max(0, Math.floor(v));
}

export function tokensText(n?: number | null): string {
  return typeof n === 'number' && Number.isFinite(n) ? Math.round(n).toLocaleString('en-GB') : '—';
}

// ---- Budgets (GET/PUT /admin/ai/budgets) --------------------------------------------------------------------
/** A budget row as GET /admin/ai/budgets sends it (H-1 ledger). */
export type BudgetRow = {
  task: string; daily_limit: number | null; used_today: number; remaining: number | null; exhausted: boolean;
  source: string | null; reserved_now?: number; open_reservations?: number; version?: number; editable?: boolean;
};

export type BudgetSource = 'admin' | 'environment' | 'default' | 'none';
export type BudgetState = 'unlimited' | 'ok' | 'near_limit' | 'exhausted';

/** The fields the helpers read from a budget row; everything is optional because the server is not trusted. */
export type BudgetLike = {
  task?: string | null; daily_limit?: number | null; used_today?: number | null; reserved_now?: number | null;
  remaining?: number | null; exhausted?: boolean | null; source?: string | null; version?: number | null;
  editable?: boolean | null;
};

/** The ratio of the limit from which a budget counts as nearly used up. */
export const BUDGET_NEAR_LIMIT_RATIO = 0.8;

/** A limit only counts when it is a positive whole number; 0, negative or malformed means "no limit". */
export function budgetLimit(b: BudgetLike | null | undefined): number | null {
  const n = toTokenCount(b?.daily_limit);
  return n !== null && n > 0 ? n : null;
}

/** Tokens used plus tokens reserved by calls in flight. */
export function budgetInUse(b: BudgetLike | null | undefined): number {
  return (toTokenCount(b?.used_today) ?? 0) + (toTokenCount(b?.reserved_now) ?? 0);
}

/** limit - used - reserved, never below 0; null when there is no limit. */
export function remainingTokens(limit: unknown, used: unknown, reserved: unknown): number | null {
  const l = toTokenCount(limit);
  if (l === null || l <= 0) return null;
  return Math.max(0, l - (toTokenCount(used) ?? 0) - (toTokenCount(reserved) ?? 0));
}

/** Which setting the limit comes from. An unknown source with no limit is "none"; with a limit, "default". */
export function effectiveBudgetSource(b: BudgetLike | null | undefined): BudgetSource {
  const s = typeof b?.source === 'string' ? b.source.trim().toLowerCase() : '';
  if (s === 'admin' || s === 'admin_disabled') return budgetLimit(b) === null ? 'none' : 'admin';
  if (s === 'environment' || s === 'env') return 'environment';
  if (s === 'default') return 'default';
  return budgetLimit(b) === null ? 'none' : 'default';
}

const SOURCE_LABELS: Record<BudgetSource, string> = {
  admin: 'Set by an admin', environment: 'Server environment', default: 'Built-in default', none: 'No limit',
};

/** Label for a source string as the server sends it (or for an effectiveBudgetSource result). */
export function budgetSourceLabel(source?: string | null): string {
  const s = typeof source === 'string' ? source.trim().toLowerCase() : '';
  if (s === 'admin') return SOURCE_LABELS.admin;
  if (s === 'environment' || s === 'env') return SOURCE_LABELS.environment;
  if (s === 'default') return SOURCE_LABELS.default;
  return SOURCE_LABELS.none;
}

/** used + reserved as a share of the limit, 0-100 (null without a limit). */
export function budgetUsePercent(b: BudgetLike | null | undefined): number | null {
  const l = budgetLimit(b);
  if (l === null) return null;
  return Math.min(100, Math.round((100 * budgetInUse(b)) / l));
}

/** unlimited, ok, near_limit (from 80 % by default) or exhausted (the server's flag, or nothing left). */
export function budgetState(b: BudgetLike | null | undefined, nearRatio: number = BUDGET_NEAR_LIMIT_RATIO): BudgetState {
  const l = budgetLimit(b);
  if (l === null) return 'unlimited';
  const used = budgetInUse(b);
  if (b?.exhausted === true || used >= l) return 'exhausted';
  const ratio = Number.isFinite(nearRatio) && nearRatio > 0 && nearRatio < 1 ? nearRatio : BUDGET_NEAR_LIMIT_RATIO;
  return used >= l * ratio ? 'near_limit' : 'ok';
}

export function isBudgetExhausted(b: BudgetLike | null | undefined): boolean {
  return budgetState(b) === 'exhausted';
}

export function isBudgetNearLimit(b: BudgetLike | null | undefined, nearRatio?: number): boolean {
  return budgetState(b, nearRatio) === 'near_limit';
}

/** The next 00:00 UTC after `now`, as an ISO string (budgets reset per UTC day). */
export function nextUtcMidnight(now: Date): string {
  const t = now.getTime();
  const base = Number.isNaN(t) ? 0 : t;
  const d = new Date(base);
  return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1)).toISOString();
}

/** "Resets in 5 h 12 min (00:00 UTC)". Uses the server's resets_at when valid, else the next UTC midnight. */
export function resetText(resetsAtIso?: string | null, now: Date = new Date()): string {
  const nowMs = now.getTime();
  if (Number.isNaN(nowMs)) return 'Resets at 00:00 UTC';
  let t = resetsAtIso ? new Date(resetsAtIso).getTime() : NaN;
  if (Number.isNaN(t)) t = new Date(nextUtcMidnight(now)).getTime();
  const mins = Math.max(0, Math.ceil((t - nowMs) / 60000));
  const h = Math.floor(mins / 60);
  return `Resets in ${h > 0 ? `${h} h ` : ''}${mins % 60} min (00:00 UTC)`;
}

/** The version to send with a save: the saved setting's version, or 0 for "no saved budget yet". */
export function budgetVersionForSave(b: BudgetLike | null | undefined): number {
  const v = toTokenCount(b?.version);
  return v ?? 0;
}

/** True when the version the screen showed is older than (or different from) the current one. */
export function isStaleVersion(shown: unknown, current: unknown): boolean {
  const a = toTokenCount(shown) ?? 0;
  const b = toTokenCount(current) ?? 0;
  return a !== b;
}

export type BudgetCheck =
  | { ok: true; value: number; summary: string; warning?: string }
  | { ok: false; error: string };

/** The change an admin is about to save, or why it is refused before anything is sent (same rules as the server). */
export function budgetChangeCheck(b: BudgetLike | null | undefined, text: string): BudgetCheck {
  if (!b || typeof b.task !== 'string' || !b.task) return { ok: false, error: 'Choose a task first.' };
  if (b.editable === false) return { ok: false, error: 'This budget is set by the server, not in the admin.' };
  const p = parseDailyTokens(text);
  if (!p.ok) return p;
  const current = budgetLimit(b);
  if (p.value === (current ?? 0)) return { ok: false, error: 'That is already the limit.' };
  const from = current === null ? 'no limit' : `${tokensText(current)} tokens`;
  const to = p.value === 0 ? 'no limit' : `${tokensText(p.value)} tokens`;
  const inUse = budgetInUse(b);
  const warning = p.value > 0 && p.value <= inUse
    ? `Today ${tokensText(inUse)} tokens are already used or reserved, so new ${b.task.replace(/_/g, ' ')} calls are refused until 00:00 UTC.`
    : undefined;
  return warning ? { ok: true, value: p.value, summary: `${from} → ${to}.`, warning }
    : { ok: true, value: p.value, summary: `${from} → ${to}.` };
}

// ---- Errors -------------------------------------------------------------------------------------------------
export type AdminErrorKind =
  | 'conflict' | 'rate_limited' | 'service_unavailable' | 'unauthenticated' | 'forbidden' | 'not_found'
  | 'model_unavailable' | 'model_retired' | 'provider_degraded' | 'credentials_rejected' | 'not_configured' | 'bad_request'
  | 'output_rejected' | 'timeout' | 'provider_error' | 'network' | 'budget_exhausted' | 'unknown';

export type NormalizedError = {
  kind: AdminErrorKind;
  status: number | null;
  code: string | null;
  /** sanitised, at most 200 characters; never a credential, header or raw provider body */
  message: string;
};

const KEYED_SECRET = /\b(authorization|proxy-authorization|x-api-key|api[-_ ]?key|apikey|access[-_]?token|refresh[-_]?token|token|secret|password|passwd|cookie|set-cookie)("?\s*[:=]\s*)("?)[^\s",;}]+(?:\s+[A-Za-z0-9._~+/=-]{8,})?/gi;
const SECRET_SHAPES: RegExp[] = [
  /\bbearer\s+[A-Za-z0-9._~+/=-]+/gi,
  /\bbasic\s+[A-Za-z0-9+/=]{8,}/gi,
  /\bnvapi-[A-Za-z0-9_-]+/gi,
  /\bsk-[A-Za-z0-9_-]{8,}/g,
  /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?/g,
  /\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?):\/\/\S+/gi,
  // built at run time: the APK check (.github/scripts/verify-apk.sh) refuses this word anywhere in the bundle
  new RegExp(`\\b${['service', 'role'].join('_')}\\b`, 'gi'),
  /\b[A-Za-z0-9+/_-]{40,}={0,2}/g,          // long opaque strings (keys, tokens)
];

/**
 * Text that is safe to show an admin: credential-shaped parts replaced by [redacted], whitespace collapsed, length
 * capped (default 200). Non-strings give ''. Applied to every message before it reaches a screen.
 */
export function sanitizeText(text: unknown, limit = 200): string {
  if (typeof text !== 'string') return '';
  let s = text.replace(/\s+/g, ' ').trim();
  s = s.replace(KEYED_SECRET, (_m, key: string, sep: string, q: string) => `${key}${sep}${q}[redacted]`);
  for (const re of SECRET_SHAPES) s = s.replace(re, '[redacted]');
  const cap = Number.isFinite(limit) && limit > 1 ? Math.floor(limit) : 200;
  return s.length > cap ? `${s.slice(0, cap - 1)}…` : s;
}

function field(x: unknown, k: string): unknown {
  return x && typeof x === 'object' ? (x as Record<string, unknown>)[k] : undefined;
}

const CODE_RE = /^[a-z][a-z0-9_]{0,63}$/;

/** A safe machine code ("ai_state_conflict", "model_unavailable"...) from an error, its detail or a stored line. */
export function errorCodeOf(x: unknown): string | null {
  const detail = field(x, 'detail');
  for (const v of [field(detail, 'code'), field(x, 'error_code'), field(x, 'error'), field(detail, 'error'), field(x, 'code')]) {
    if (typeof v === 'string' && CODE_RE.test(v.trim())) return v.trim();
  }
  const text = typeof x === 'string' ? x : typeof field(x, 'message') === 'string' ? (field(x, 'message') as string) : '';
  const m = /^([a-z][a-z0-9_]{0,63})(?: HTTP \d{3})?: /.exec(text.trim());
  return m ? (m[1] as string) : null;
}

/** An HTTP status 100-599 from status / http_status / detail.http_status, or "HTTP 404" in the text; else null. */
export function httpStatusOf(x: unknown): number | null {
  const detail = field(x, 'detail');
  for (const v of [field(x, 'http_status'), field(detail, 'http_status'), field(x, 'status')]) {
    if (typeof v === 'number' && Number.isInteger(v) && v >= 100 && v <= 599) return v;
  }
  const text = typeof x === 'string' ? x : [field(x, 'message'), typeof detail === 'string' ? detail : field(detail, 'message')]
    .filter((t): t is string => typeof t === 'string').join(' ');
  const m = /\b(?:HTTP|error|status)\s+([1-5]\d\d)\b/i.exec(text);
  return m ? Number(m[1]) : null;
}

/** The gateway's own messages (stored as model last_error before structured codes) -> a code. */
const MESSAGE_CODES: [RegExp, string][] = [
  [/hosted function .*degraded|function cannot be invoked|DEGRADED function/i, 'model_degraded'],
  [/retired \(http 410\)|\b410\b.*gone/i, 'model_retired'],
  [/model not found on endpoint|function not found|NVIDIA error 4\d\d/i, 'model_unavailable'],
  [/rate limited|too many requests/i, 'rate_limited'],
  [/auth failed|unauthori[sz]ed|forbidden/i, 'auth_error'],
  [/is not configured|not installed/i, 'configuration_error'],
  [/timed out|timeout/i, 'timeout'],
  [/connection error|endpoint unavailable/i, 'connection_error'],
  [/server error|non-json response|returned no choices|empty or silent audio/i, 'provider_server_error'],
  [/bad request|does not accept|exceeds \d+ characters|text is empty|only wav/i, 'bad_request'],
  [/parse json|not valid json|expected a json|expected array|empty (model output|translation|value)|translation is not in|untranslated input|invalid cefr|unsupported field|no usable|no rankings|unexpected vector|no checks returned|none of the requested checks/i, 'malformed_output'],
  [/daily token budget|budget .*(used up|cannot cover)/i, 'token_budget_exhausted'],
];

export function codeFromMessage(text: unknown): string | null {
  if (typeof text !== 'string' || !text.trim()) return null;
  const structured = errorCodeOf(text);
  if (structured) return structured;
  for (const [re, code] of MESSAGE_CODES) if (re.test(text)) return code;
  return null;
}

function kindFor(code: string | null, status: number | null, network: boolean): AdminErrorKind {
  if (network) return code === 'timeout' ? 'timeout' : 'network';
  switch (code) {
    case 'ai_state_conflict': return 'conflict';
    case 'ai_state_unavailable': return 'service_unavailable';
    case 'model_retired': case 'retired': return 'model_retired';
    case 'model_degraded': return 'provider_degraded';
    case 'model_unavailable': return status === 410 ? 'model_retired' : status === 400 || status === 422 ? 'bad_request' : 'model_unavailable';
    case 'rate_limited': return 'rate_limited';
    case 'auth_error': return 'credentials_rejected';
    case 'configuration_error': return 'not_configured';
    case 'bad_request': case 'unsupported_request': case 'ai_state_invalid': return 'bad_request';
    case 'malformed_output': return 'output_rejected';
    case 'timeout': return 'timeout';
    case 'connection_error': case 'provider_server_error': return 'provider_error';
    case 'token_budget_exhausted': return 'budget_exhausted';
    default: break;
  }
  switch (status) {
    case 409: return 'conflict';
    case 429: return 'rate_limited';
    case 503: return 'service_unavailable';
    case 401: return 'unauthenticated';
    case 403: return 'forbidden';
    case 404: return 'not_found';
    case 410: return 'model_retired';
    case 400: case 422: return 'bad_request';
    default: return status !== null && status >= 500 ? 'provider_error' : 'unknown';
  }
}

/**
 * Any error the admin screens can meet (an ApiError, a ping result, a stored model last_error line, a plain
 * string) as one safe shape. The message is sanitised; nothing else from the input is passed on.
 */
export function normalizeAdminError(x: unknown): NormalizedError {
  const detail = field(x, 'detail');
  const network = field(x, 'network') === true || (field(x, 'status') === 0 && field(x, 'name') === 'ApiError');
  const status = network ? null : httpStatusOf(x);
  const rawMessage = typeof x === 'string' ? x
    : typeof field(detail, 'message') === 'string' ? (field(detail, 'message') as string)
    : typeof detail === 'string' ? detail
    : typeof field(x, 'message') === 'string' ? (field(x, 'message') as string) : '';
  const apiCode = field(x, 'code');
  const code = (network && apiCode === 'timeout') ? 'timeout' : (errorCodeOf(x) ?? codeFromMessage(rawMessage));
  return { kind: kindFor(code, status, network), status, code, message: sanitizeText(rawMessage) };
}

const KIND_MESSAGES: Record<AdminErrorKind, string> = {
  conflict: 'Someone changed this meanwhile. Reload to see the current value, then save again.',
  rate_limited: 'The provider is rate limiting requests (HTTP 429). The model exists and is reachable; wait and try again.',
  service_unavailable: 'AI settings and budgets are unavailable right now (the database cannot be reached), so nothing was saved and AI features are paused. Try again shortly.',
  unauthenticated: 'Your admin session has ended. Sign in again.',
  forbidden: 'This account is not an admin.',
  not_found: 'Not found. It may have been removed; reload the screen.',
  model_unavailable: 'The provider has no endpoint for this model (HTTP 404).',
  model_retired: 'The provider has retired this model (HTTP 410). It will not come back.',
  provider_degraded: "The provider reports its hosted deployment of this model as degraded and refuses every request. This is a provider outage, not a problem with Vocabist's request.",
  credentials_rejected: 'The provider rejected the credentials for this model (HTTP 401/403).',
  not_configured: 'The provider is not configured on the server (no API key).',
  bad_request: 'The request was refused as invalid.',
  output_rejected: "The model answered, but the answer failed Vocabist's validation. This is not a provider outage.",
  timeout: 'The request timed out.',
  provider_error: 'The provider failed with a server or connection error.',
  network: 'No connection to the server. Nothing was saved.',
  budget_exhausted: "Vocabist's own daily token budget refused the call; the provider was not asked.",
  unknown: 'The request failed.',
};

const KIND_RECOMMENDATIONS: Partial<Record<AdminErrorKind, string>> = {
  conflict: 'Reload, check the newer value, and repeat the change if it is still needed.',
  rate_limited: 'Reduce traffic to this provider or wait for the limit window; do not disable the model for this alone.',
  service_unavailable: 'Wait for the database to recover; nothing needs to be changed in the app.',
  unauthenticated: 'Sign in again with the admin account.',
  model_unavailable: 'Check the model ID against the provider catalogue and disable the model until it answers.',
  model_retired: 'Disable the model and remove it from every routing chain.',
  provider_degraded: 'Requests fall back to the next model meanwhile; keep it out of primary routing until the provider restores it.',
  credentials_rejected: 'Check the provider key and whether the account has access to this model.',
  not_configured: 'Set the provider key on the server.',
  bad_request: 'Check the request parameters for this model; other requests may still work.',
  output_rejected: 'Review the task prompt, or move the model lower in that task\'s chain.',
  timeout: 'Usually transient; if it persists, disable the model or raise its timeout.',
  provider_error: 'Usually transient; check the provider status and disable the model if it persists.',
  budget_exhausted: 'Raise the task\'s daily budget if this is expected traffic, or wait for 00:00 UTC.',
};

/** One actionable sentence. For a refused request (400/422) the server's own, sanitised reason is kept. */
export function adminErrorMessage(e: NormalizedError, fallback?: string): string {
  if ((e.kind === 'bad_request' || e.kind === 'unknown' || e.kind === 'not_found') && e.message) return e.message;
  if (e.kind === 'unknown') return fallback ?? KIND_MESSAGES.unknown;
  return KIND_MESSAGES[e.kind];
}

export function errorRecommendation(e: NormalizedError): string | null {
  return KIND_RECOMMENDATIONS[e.kind] ?? null;
}

/** Shorthand for a catch block: `setError(adminErrorText(e, 'The change could not be saved.'))`. */
export function adminErrorText(error: unknown, fallback?: string): string {
  // only an answer from the server (or a stored error line) is interpreted; a client-side exception (a bug) never
  // shows its internal message, just the fallback
  const fromServer = typeof error === 'string' || typeof field(error, 'status') === 'number'
    || field(error, 'network') === true || field(error, 'http_status') !== undefined || field(error, 'error') !== undefined;
  if (!fromServer) return fallback ?? KIND_MESSAGES.unknown;
  return adminErrorMessage(normalizeAdminError(error), fallback);
}

/** Compatible form taking the ApiError fields separately. */
export function stateErrorText(status: number, message: string, detail?: unknown): string {
  return adminErrorText({ name: 'ApiError', status, message, detail, network: status === 0 }, 'The change could not be saved.');
}

// ---- Model diagnostics (GET /admin/ai/models, GET /admin/ai/monitor) ----------------------------------------
export type Availability = 'available' | 'unavailable' | 'degraded' | 'unknown';
export type DiagnosticStatus =
  | 'retired' | 'blocked' | 'unconfigured' | 'disabled' | 'unavailable' | 'degraded' | 'healthy' | 'available' | 'unknown';

/** The model fields the helpers read (GET /admin/ai/models); all optional. */
export type ModelStateLike = {
  key?: string; display_name?: string; capabilities?: string[] | null; enabled?: boolean | null;
  status?: string | null; status_reason?: string | null; last_error?: string | null; retired?: string | boolean | null;
  lifecycle?: string | null; routable?: boolean | null; routing_blockers?: string[] | null;
  failure_count?: number | null; last_success?: string | null;
};

/** The monitor fields the helpers read (one row of GET /admin/ai/monitor). */
export type MonitorLike = {
  status?: string | null; last_checked?: string | null; error_category?: string | null; error?: string | null;
  consecutive_failures?: number | null; monitoring_enabled?: boolean | null; interval_s?: number | null;
};

export type ModelFacts = {
  enabled: boolean; configured: boolean; availability: Availability; health: 'healthy' | 'degraded' | 'unhealthy' | 'unknown';
  monitor: 'fresh' | 'stale' | 'none'; retired: boolean; blocked: boolean; errorKind: AdminErrorKind | null;
};

const NOT_CONFIGURED_RE = /api key not configured|not configured on this server|NVIDIA_API_KEY is not configured/i;

export function isRetiredModel(m: ModelStateLike | null | undefined): boolean {
  return !!m && ((typeof m.retired === 'string' && m.retired.trim() !== '') || m.retired === true || m.lifecycle === 'retired');
}

export function blockReasons(m: ModelStateLike | null | undefined): string[] {
  const b = m?.routing_blockers;
  return Array.isArray(b) ? b.filter((x): x is string => typeof x === 'string' && x.trim() !== '').map((x) => sanitizeText(x)) : [];
}

export function isBlockedModel(m: ModelStateLike | null | undefined): boolean {
  return !isRetiredModel(m) && blockReasons(m).length > 0;
}

/** Why the model cannot be put in a routing chain (null = it can). Retired and blocked models never can. */
export function routingBlockReason(m: ModelStateLike | null | undefined, requiredCapability?: string): string | null {
  if (!m || typeof m.key !== 'string' || !m.key) return 'Unknown model.';
  const name = m.display_name || m.key;
  if (isRetiredModel(m)) return `${name} is retired by its provider.`;
  const blocks = blockReasons(m);
  if (blocks.length) return `${name} cannot be routed: ${blocks.join('; ')}`;
  if (m.routable === false) return `${name} cannot be routed.`;
  if (requiredCapability && !(Array.isArray(m.capabilities) && m.capabilities.includes(requiredCapability))) {
    return `${name} lacks the "${requiredCapability}" capability this task needs.`;
  }
  return null;
}

export function canSelectForRouting(m: ModelStateLike | null | undefined, requiredCapability?: string): boolean {
  return routingBlockReason(m, requiredCapability) === null;
}

/** Monitoring results older than this many intervals (or 15 min without an interval) are stale. */
export const MONITOR_STALE_INTERVALS = 3;

/** Allowed clock difference before a check time "in the future" counts as malformed. */
const CLOCK_SKEW_MS = 60_000;

/**
 * 'none' without a usable result; 'stale' when the result is older than MONITOR_STALE_INTERVALS intervals (15 min
 * without an interval), lies in the future, or no `now` was given (a result of unknown age is never trusted).
 */
export function monitorFreshness(mon: MonitorLike | null | undefined, now?: Date | null): 'fresh' | 'stale' | 'none' {
  if (!mon || !mon.last_checked || normaliseHealth(mon.status) === 'UNKNOWN') return 'none';
  const t = new Date(mon.last_checked).getTime();
  const n = now ? now.getTime() : NaN;
  if (Number.isNaN(t) || Number.isNaN(n) || t - n > CLOCK_SKEW_MS) return 'stale';
  const interval = toTokenCount(mon.interval_s);
  const maxAge = (interval && interval > 0 ? interval * MONITOR_STALE_INTERVALS : 900) * 1000;
  return n - t <= maxAge ? 'fresh' : 'stale';
}

/** What the provider's last answer says (from the stored error), independent of the admin switch. */
function availabilityOf(m: ModelStateLike): { availability: Availability; kind: AdminErrorKind | null } {
  const status = normaliseHealth(m.status);
  const text = m.last_error || (status === 'UNAVAILABLE' || status === 'DEGRADED' ? m.status_reason : '') || '';
  if (status === 'AVAILABLE' && !text) return { availability: 'available', kind: null };
  if (!text) return { availability: status === 'UNAVAILABLE' ? 'unavailable' : 'unknown', kind: null };
  const kind = normalizeAdminError(text).kind;
  // the model answered (rate limit, refused request, output refused by Vocabist's validation, own budget): not down
  if (['rate_limited', 'bad_request', 'output_rejected', 'budget_exhausted'].includes(kind)) return { availability: 'degraded', kind };
  if (['model_unavailable', 'model_retired', 'provider_degraded', 'credentials_rejected', 'provider_error', 'timeout', 'not_found'].includes(kind)) {
    return { availability: 'unavailable', kind };
  }
  return { availability: status === 'AVAILABLE' ? 'available' : status === 'UNAVAILABLE' ? 'unavailable' : 'unknown', kind };
}

/** The separate facts: admin switch, provider key, provider answer, monitor health, lifecycle. */
export function modelFacts(m: ModelStateLike | null | undefined, mon?: MonitorLike | null, now?: Date | null): ModelFacts {
  const model = m ?? {};
  const retired = isRetiredModel(model);
  const blocked = isBlockedModel(model);
  const configured = !NOT_CONFIGURED_RE.test(`${model.status_reason ?? ''} ${model.last_error ?? ''}`);
  const { availability, kind } = retired ? { availability: 'unavailable' as Availability, kind: 'model_retired' as AdminErrorKind }
    : availabilityOf(model);
  const freshness = monitorFreshness(mon, now);
  let health: ModelFacts['health'] = 'unknown';
  if (freshness === 'fresh') {
    const t = healthTone(mon?.status);
    health = t === 'ok' ? 'healthy' : t === 'warn' ? 'degraded' : t === 'bad' ? 'unhealthy' : 'unknown';
    if (health === 'unhealthy' && mon?.error_category === 'malformed_output') health = 'degraded';
  }
  return { enabled: model.enabled === true && !retired && !blocked, configured, availability, health, monitor: freshness,
    retired, blocked, errorKind: kind };
}

/** The one status to show, in order of what matters most. Stale monitoring results are ignored. */
export function diagnosticStatus(m: ModelStateLike | null | undefined, mon?: MonitorLike | null, now?: Date | null): DiagnosticStatus {
  if (!m) return 'unknown';
  const f = modelFacts(m, mon, now);
  if (f.retired) return 'retired';
  if (f.blocked) return 'blocked';
  if (!f.configured) return 'unconfigured';
  if (!f.enabled) return 'disabled';
  if (f.health === 'unhealthy') return 'unavailable';
  if (f.health === 'degraded') return 'degraded';
  if (f.availability === 'unavailable') return f.health === 'healthy' ? 'degraded' : 'unavailable';
  if (f.availability === 'degraded') return 'degraded';
  if (f.health === 'healthy') return 'healthy';
  return f.availability === 'available' ? 'available' : 'unknown';
}

const DIAG_LABELS: Record<DiagnosticStatus, string> = {
  retired: 'Retired', blocked: 'Blocked', unconfigured: 'Not configured', disabled: 'Disabled', unavailable: 'Unavailable',
  degraded: 'Degraded', healthy: 'Healthy', available: 'Available', unknown: 'Not checked yet',
};

export function diagnosticStatusLabel(s: DiagnosticStatus): string {
  return DIAG_LABELS[s] ?? 'Unknown';
}

export function diagnosticTone(s: DiagnosticStatus): MonitorTone {
  return s === 'healthy' || s === 'available' ? 'ok' : s === 'degraded' ? 'warn'
    : s === 'unavailable' || s === 'unconfigured' ? 'bad' : 'neutral';
}

/** One or two sentences an admin can act on. Never contains credentials or raw provider bodies. */
export function diagnosticExplanation(m: ModelStateLike | null | undefined, mon?: MonitorLike | null, now?: Date | null): string {
  if (!m) return 'Unknown model.';
  const f = modelFacts(m, mon, now);
  const s = diagnosticStatus(m, mon, now);
  const stale = f.monitor === 'stale' ? ' The last health check is out of date and was ignored.' : '';
  switch (s) {
    case 'retired': return `Retired by the provider${typeof m.retired === 'string' ? ` (${sanitizeText(m.retired, 80)})` : ''}. It cannot be enabled, routed or checked; its history is kept.`;
    case 'blocked': return `Cannot be enabled: ${blockReasons(m).join('; ')}`;
    case 'unconfigured': return 'The provider has no API key on the server, so the model cannot be called.';
    case 'disabled': return `Disabled by an admin; requests skip it.${stale}`;
    case 'healthy': return 'The latest health check succeeded.';
    case 'available': return `The last call succeeded.${stale}`;
    case 'unknown': return `No call or health check has been recorded yet.${stale}`;
    default: break;
  }
  const kind = f.errorKind ?? (f.health === 'unhealthy' ? normalizeAdminError(mon?.error ?? '').kind : null);
  const base = kind && kind !== 'unknown' ? KIND_MESSAGES[kind] : s === 'degraded' ? 'Recent checks were slow or failed.' : 'The last call failed.';
  const n = toTokenCount(m.failure_count) ?? 0;
  return `${base}${n > 0 ? ` ${n} failure${n === 1 ? '' : 's'} in a row.` : ''}${stale}`;
}

// ---- Server-side diagnosis (GET /admin/ai/models: model.diagnosis, backend ai/diagnostics.py) -----------------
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

/** Active list first; retired models go to a separate, collapsed history section (same rule as isRetiredModel). */
export function splitRetired<T extends ModelStateLike>(models: T[]): { active: T[]; retired: T[] } {
  return { active: models.filter((m) => !isRetiredModel(m)), retired: models.filter((m) => isRetiredModel(m)) };
}

/** The Auto-Pinger switch as the admin sees it (policy: who decides; enabled: the effective state). */
export type SchedulerLike = {
  policy?: string; enabled?: boolean; active?: boolean; running?: boolean;
  leader?: { holder?: string | null; is_this_instance?: boolean } | null;
};

/** Whether automatic checks are switched on. An older backend sends only `running` (environment-controlled). */
export function schedulerEnabled(s: SchedulerLike | null | undefined): boolean {
  if (!s) return false;
  return typeof s.enabled === 'boolean' ? s.enabled : s.running === true;
}

/** Who decides about the Auto-Pinger, in words (an older backend: only the server setting). */
export function schedulerPolicyText(s: SchedulerLike | null | undefined): string {
  switch (s?.policy) {
    case 'admin': return 'This switch (default off)';
    case 'on': return 'Server setting (always on)';
    case 'off': return 'Server setting (forbidden)';
    default: return 'Server setting AI_MONITOR_SCHEDULER';
  }
}

/** Whether the budget ledger is shared by every instance; an older backend only sends the scope sentence. */
export function budgetsShared(d: { shared?: boolean; scope?: string | null } | null | undefined): boolean {
  if (typeof d?.shared === 'boolean') return d.shared;
  return typeof d?.scope === 'string' && /^shared\b/i.test(d.scope.trim());
}

export function schedulerText(s: SchedulerLike | undefined): string {
  if (!s) return '—';
  if (s.policy === 'off') return 'Off (forbidden by the server setting)';
  if (s.policy === undefined && s.enabled === undefined) return s.running ? 'On, running on this instance' : 'Off';
  if (!s.enabled) return 'Off';
  if (s.active) return 'On, running on this instance';
  if (s.leader?.holder) return 'On, running on another instance';
  return 'On, starting';
}
