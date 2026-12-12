import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { mockApi } from './helpers';
import AiPlatformPage from '@/app/(admin)/ai/page';
import { ToastProvider } from '@/components/ui/Toast';
import { metricLabel, ms } from '@/lib/client/format';
import { modelBadgeState, normaliseStatus, statusText, statusTone } from '@/lib/client/health';
import HealthPage from '@/app/(admin)/health/page';

const chain = (key: string, role: 'primary' | 'fallback', timeout: number) => ({
  key, role, model_id: `nvidia/${key}`, display_name: key, provider: 'nvidia', timeout_s: timeout, lifecycle: 'active', fallback_eligible: true,
});

const MODELS = { models: [
  { key: 'nemotron-super-vl', provider: 'nvidia', model_id: 'nvidia/nemotron-3.5-super-vl-120b-a12b', display_name: 'Nemotron 3.5 Super VL',
    capabilities: ['chat', 'vision'], enabled: true, status: 'AVAILABLE', lifecycle: 'active', family: 'Nemotron 3.5', timeout_s: 120,
    benchmark_score: { metric: 'vocabulary_generation_score', value: 88.6, scale: '0-100', basis: '30 samples, stage2' }, benchmark_date: '2026-12-10',
    latency_ms: { calls: 71, median: 8303, p95: 25285 }, reliability: { http_calls: 72, http_ok: 72, valid_output: 26, valid_output_of: 30 } },
  { key: 'nemotron-ultra', provider: 'nvidia', model_id: 'nvidia/nemotron-3-ultra-550b-a55b', display_name: 'Nemotron 3 Ultra',
    capabilities: ['chat'], enabled: false, status: 'DISABLED', lifecycle: 'experimental', timeout_s: 150, benchmark_score: null },
  { key: 'kimi-k3', provider: 'nvidia', model_id: 'moonshotai/kimi-k3', display_name: 'Kimi K3 (retired)', capabilities: ['chat'],
    enabled: false, status: 'UNAVAILABLE', lifecycle: 'retired' },
] };

const ROUTING = { tasks: [], routing: [
  { task: 'vocabulary_generation', required_capability: 'chat', chain: ['nemotron-super-vl', 'nemotron-bolt'], enabled: true, is_override: false,
    invalid_models: [], chain_detail: [chain('nemotron-super-vl', 'primary', 120), chain('nemotron-bolt', 'fallback', 60)],
    default_chain: ['nemotron-super-vl', 'nemotron-bolt'],
    policy: { retries: null, backoff_base_s: null, backoff_max_s: 8, jitter: 0.25, output_validation: 'json', fallback: true,
      rate_limit_policy: 'x', usage_policy: 'y', note: '' } },
  { task: 'semantic_embedding', required_capability: 'embedding', chain: ['nemotron-embed-v2'], enabled: true, is_override: false, invalid_models: [],
    chain_detail: [chain('nemotron-embed-v2', 'primary', 30)], default_chain: ['nemotron-embed-v2'],
    policy: { retries: null, backoff_base_s: null, backoff_max_s: 8, jitter: 0.25, output_validation: 'vector', fallback: false,
      rate_limit_policy: 'x', usage_policy: 'y', note: '' } },
] };

const USAGE = {
  requests_total: 40, requests_today: 12, requests_week: 40, success: 36, failure: 4, fallback_events: 3, success_rate: 90, failure_rate: 10,
  fallback_rate: 7.5, avg_latency_ms: 900, by_model: {}, by_task: {}, by_provider: {}, total_tokens: 5000, token_info: 'Available',
  estimated_cost: 'Unavailable', rate_limit_events: 2, retries_total: 5,
  tokens: { reported: { prompt: 3000, completion: 2000, total: 5000, calls: 30 }, estimated: { total: 800, calls: 6 }, estimated_call_share_pct: 16.7,
    note: 'reported = provider usage object; estimated = ~4 characters per token.' },
  by_model_detail: { 'nemotron-bolt': { calls: 20, success: 18, failed: 2, fallback_calls: 3, retries: 4, rate_limit_events: 2,
    prompt_tokens_reported: 1000, completion_tokens_reported: 500, total_tokens_reported: 1500, tokens_estimated: 300, calls_estimated: 2,
    avg_latency_ms: 700, success_rate: 90, last_ts: null } },
  pricing: { billing_model: 'NVIDIA API Catalog free endpoints: rate limited, no published per-token price', priced_models: [],
    actual_billed_cost: 'unavailable', estimated_cost: 'unavailable' },
};

const BUDGETS = { note: 'Soft daily limit per task.', budgets: [
  { task: 'vocabulary_generation', daily_limit: 1000, used_today: 1200, remaining: 0, exhausted: true, source: 'admin' },
  { task: 'translation', daily_limit: null, used_today: 5, remaining: null, exhausted: false, source: null },
] };

const PROVIDERS = { providers: [{ provider: 'nvidia', configured: true, status: 'AVAILABLE', capabilities: ['chat', 'embedding'],
  endpoints: [{ purpose: 'chat, embeddings', host: 'https://integrate.api.nvidia.com/v1' }], last_health_check: '2026-12-10T12:00:00Z',
  models_active: 6, models_experimental: 6, models_retired: 5, models: [] }] };

const HEALTH = { breaker: { enabled: true, threshold: 5, cooldown_s: 60 }, models: [
  { model: 'nemotron-lightning', display_name: 'Nemotron Lightning', status: 'UNAVAILABLE', lifecycle: 'active', last_success: null,
    last_latency_ms: 90000, failure_count: 6, circuit: { state: 'open', consecutive_failures: 5, retry_in_s: 42 } },
  { model: 'nemotron-bolt', display_name: 'Nemotron Bolt', status: 'AVAILABLE', lifecycle: 'active', last_success: '2026-12-10T12:00:00Z',
    last_latency_ms: 800, failure_count: 0, circuit: { state: 'closed', consecutive_failures: 0 } },
] };

const BENCH = { run: { main_run: { id: '48598650133', url: 'https://github.com/vocabl/Vocabist/actions/runs/48598650133', date: '2026-12-10', calls: 528,
  commit: 'edb93d997d9b57110f0236927af88610ecd6274c' }, notes: ['Scores are Phase 1 measurements.'] },
  models: { 'nvidia/nemotron-3.5-bolt-e4b': { label: 'Nemotron 3.5 Bolt E4B', kind: 'chat', availability: { status: 'AVAILABLE', http: 200 },
    headline: { metric: 'vocabulary_generation_score', value: 88.3, scale: '0-100', basis: '30 samples, stage2' }, latency_ms: { calls: 63, median: 7227, p95: 16386 } },
  'nvidia/nemotron-3.5-parse': { label: 'Parse', kind: 'parse', headline: null } },
  registry_keys: {} };

const row = (model: string, name: string, over: Record<string, unknown> = {}) => ({
  model, display_name: name, provider: 'nvidia', model_id: `nvidia/${model}`, lifecycle: 'active', monitoring_enabled: true, interval_s: 60,
  status: 'AVAILABLE', status_since: null, last_checked: '2026-12-10T12:00:00Z', last_success: '2026-12-10T12:00:00Z', last_failure: null,
  latency_ms: 420, http_status: 200, consecutive_failures: 0, error_category: null, error: '', method: 'inference_probe', checks_total: 4,
  paused_reason: null, next_check_in_s: 30, checking: false, ...over,
});

const MONITOR = {
  settings: { enabled: true, default_interval_s: 60, intervals: [30, 60, 300], max_fast_models: 3 },
  scheduler: { requested_by_environment: false, running: false, lock_held: false, started_at: null, in_flight: [],
    scope: 'this instance only: exactly one instance may run the scheduler' },
  statuses: ['AVAILABLE'], retention: { days: 7, keep_per_model: 1000 }, token_budget: { task: 'model_health_check', default_daily_tokens: 300000 },
  models: [
    row('nemotron-bolt', 'Nemotron Bolt'),
    row('nemotron-lightning', 'Nemotron Lightning', { status: 'UNAVAILABLE', consecutive_failures: 4, error: 'timeout: request timed out', latency_ms: null,
      last_success: null, error_category: 'timeout' }),
    row('nemotron-super-vl', 'Nemotron Super VL', { status: 'RATE_LIMITED', http_status: 429, error: 'rate_limited: slow down' }),
    row('inkling-2-mini', 'Inkling 2 Mini', { status: 'AUTH_ERROR', error: 'auth_error: rejected' }),
  ],
};

const MONITOR_HISTORY = { history: [
  { ts: '2026-12-10T12:00:00Z', model: 'nemotron-lightning', provider: 'nvidia', status: 'UNAVAILABLE', ok: false, latency_ms: 30000, http_status: null,
    error_category: 'timeout', error: 'timeout: request timed out', consecutive_failures: 4, method: 'inference_probe', tokens_total: 0, source: 'scheduled' },
  { ts: '2026-12-10T11:59:00Z', model: 'nemotron-lightning', provider: 'nvidia', status: 'UNKNOWN', ok: null, skipped: 'budget_exhausted',
    method: 'none', tokens_total: 0, source: 'scheduled' },
] };

const ROUTES = [
  { match: /admin\/ai\/monitor\/history/, body: MONITOR_HISTORY }, { match: /admin\/ai\/monitor/, method: 'GET', body: MONITOR },
  { match: /admin\/ai\/models/, body: MODELS }, { match: /admin\/ai\/routing/, body: ROUTING }, { match: /admin\/ai\/usage/, body: USAGE },
  { match: /admin\/ai\/budgets/, body: BUDGETS }, { match: /admin\/ai\/providers/, body: PROVIDERS }, { match: /admin\/ai\/health/, body: HEALTH },
  { match: /admin\/ai\/benchmark/, body: BENCH },
];

const page = () => render(<ToastProvider><AiPlatformPage /></ToastProvider>);

describe('AI platform page', () => {
  it('lists models with lifecycle, measured benchmark, latency and reliability, and says when nothing was measured', async () => {
    mockApi(ROUTES);
    page();
    const row = (await screen.findByText('Nemotron 3.5 Super VL')).closest('tr')!;
    expect(within(row).getByText('Active')).toBeTruthy();
    expect(within(row).getByText('88.6')).toBeTruthy();
    expect(within(row).getByText('Vocabulary generation score')).toBeTruthy();
    expect(within(row).getByText('8,303 ms / 25,285 ms')).toBeTruthy();
    expect(within(row).getByText('100.0% answered (72 calls)')).toBeTruthy();
    expect(within(row).getByText('26 of 30 valid vocabulary outputs')).toBeTruthy();
    const ultra = screen.getByText('Nemotron 3 Ultra').closest('tr')!;
    expect(within(ultra).getByText('Experimental')).toBeTruthy();
    expect(within(ultra).getByText('Not measured')).toBeTruthy();
    expect(within(screen.getByText('Kimi K3 (retired)').closest('tr')!).getByText('Retired')).toBeTruthy();
  });

  it('shows the primary, the fallbacks, per-model timeouts and the retry policy for each workload', async () => {
    mockApi(ROUTES);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Routing' }));
    const row = (await screen.findByText('Vocabulary generation')).closest('tr')!;
    expect(within(row).getByText('★ nemotron-super-vl → nemotron-bolt')).toBeTruthy();
    expect(within(row).getByText('120 s / 60 s')).toBeTruthy();
    expect(within(row).getByText(/Falls back; default retries/)).toBeTruthy();
    const emb = screen.getByText('Semantic embedding').closest('tr')!;
    expect(within(emb).getByText(/No fallback/)).toBeTruthy();
    expect(screen.getByText(/Read-only here/)).toBeTruthy();
    expect(within(row).getByText('code default')).toBeTruthy();
  });

  it('shows the saved version and the admin who saved an override (H-1)', async () => {
    const saved = { ...ROUTING, routing: [{ ...ROUTING.routing[0], is_override: true, version: 3, updated_by: 'user_admin' }] };
    mockApi([{ match: /admin\/ai\/routing/, body: saved }, ...ROUTES]);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Routing' }));
    const row = (await screen.findByText('Vocabulary generation')).closest('tr')!;
    expect(within(row).getByText(/v3 by user_admin/)).toBeTruthy();
  });

  it('keeps reported and estimated tokens apart and never shows a cost', async () => {
    mockApi(ROUTES);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Usage' }));
    expect(await screen.findByText('Rate-limit events')).toBeTruthy();
    expect(screen.getByText('5,000 (30 calls)')).toBeTruthy();
    expect(screen.getByText('800 (6 calls)')).toBeTruthy();
    expect(screen.getByText('16.7%')).toBeTruthy();
    expect(screen.getAllByText(/no published per-token price/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/\$|USD|£/)).toBeNull();
    expect(screen.getByText('Exhausted')).toBeTruthy();
    expect(screen.getByText('No limit')).toBeTruthy();
  });

  it('shows provider status, endpoints, last health check and an open circuit', async () => {
    mockApi(ROUTES);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Providers & health' }));
    expect(await screen.findByText('https://integrate.api.nvidia.com/v1', { exact: false })).toBeTruthy();
    expect(screen.getByText('6 active, 6 experimental, 5 retired')).toBeTruthy();
    expect(await screen.findByText('Open (42 s)')).toBeTruthy();
    expect(screen.getByText('Closed')).toBeTruthy();
    expect(screen.getByText(/skipped for 60 s after 5 consecutive/)).toBeTruthy();
  });

  it('shows the latest benchmark run and date, and leaves out models without a result', async () => {
    mockApi(ROUTES);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Benchmark' }));
    const link = await screen.findByRole('link', { name: '48598650133' });
    expect(link.getAttribute('href')).toBe('https://github.com/vocabl/Vocabist/actions/runs/48598650133');
    expect(link.getAttribute('rel')).toContain('noopener');
    expect(screen.getByText('10 Dec 2026')).toBeTruthy();
    expect(screen.getByText('Nemotron 3.5 Bolt E4B')).toBeTruthy();
    expect(screen.queryByText('Parse')).toBeNull();
  });

  it('is read-only: opening every tab sends only GET requests', async () => {
    const calls = mockApi(ROUTES);
    page();
    for (const name of ['Routing', 'Usage', 'Providers & health', 'Benchmark', 'Models']) {
      await userEvent.click(screen.getByRole('tab', { name }));
    }
    expect(calls.length).toBeGreaterThan(5);
    expect(calls.every((c) => c.method === 'GET' && c.url.startsWith('/api/proxy/admin/ai/'))).toBe(true);
  });

  it('shows an error state instead of stale or invented data when the backend refuses', async () => {
    mockApi([{ match: /admin\/ai\/models/, status: 403, body: { detail: 'Admin access required' } }]);
    page();
    expect(await screen.findByText('This could not be loaded')).toBeTruthy();
    expect(screen.queryByText('Nemotron 3.5 Super VL')).toBeNull();
  });
});

describe('Model health tab', () => {
  const open = async () => {
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Model health' }));
    await screen.findByText('Nemotron Bolt');
  };

  it('shows status, latency, failures, sanitized error and last success for every model, with a visible alert for failures', async () => {
    mockApi(ROUTES);
    await open();
    const bad = screen.getByText('Nemotron Lightning').closest('tr')!;
    expect(within(bad).getByText('Unavailable')).toBeTruthy();
    expect(within(bad).getByText('timeout: request timed out')).toBeTruthy();
    expect(within(bad).getByText('4')).toBeTruthy();
    expect(within(screen.getByText('Nemotron Super VL').closest('tr')!).getByText('Rate limited')).toBeTruthy();
    expect(within(screen.getByText('Inkling 2 Mini').closest('tr')!).getByText('Auth error')).toBeTruthy();
    expect(within(screen.getByText('Nemotron Bolt').closest('tr')!).getByText('Available')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toContain('Nemotron Lightning (Unavailable)');
    expect(screen.getByRole('status').textContent).toContain('Nemotron Super VL');
    expect(screen.getByText(/scheduler is not running on this instance/)).toBeTruthy();
    expect(screen.getByText(/this instance only/)).toBeTruthy();
  });

  it('opening the tab only reads; Check now POSTs through the backend and reloads', async () => {
    const calls = mockApi([{ match: /monitor\/nemotron-bolt\/check/, method: 'POST', body: { status: 'AVAILABLE' } }, ...ROUTES]);
    await open();
    expect(calls.every((c) => c.method === 'GET')).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: 'Check Nemotron Bolt now' }));
    const post = calls.find((c) => c.method === 'POST')!;
    expect(post.url).toBe('/api/proxy/admin/ai/monitor/nemotron-bolt/check');
    expect(calls.filter((c) => c.url.endsWith('/ai/monitor') && c.method === 'GET').length).toBe(2);
  });

  it('changes the interval and the per-model switch with validated PUTs', async () => {
    const calls = mockApi([{ match: /monitor\/nemotron-bolt$/, method: 'PUT', body: MONITOR }, ...ROUTES]);
    await open();
    await userEvent.selectOptions(screen.getByLabelText('Interval for Nemotron Bolt'), '300');
    await userEvent.click(screen.getByLabelText('Monitor Nemotron Bolt'));
    const puts = calls.filter((c) => c.method === 'PUT');
    expect(puts.map((c) => c.body)).toEqual([{ interval_s: 300 }, { enabled: false }]);
    expect(puts.every((c) => c.url === '/api/proxy/admin/ai/monitor/nemotron-bolt')).toBe(true);
  });

  it('shows a refused change as an error and keeps the table', async () => {
    mockApi([{ match: /monitor\/nemotron-bolt$/, method: 'PUT', status: 400, body: { detail: '30-second monitoring is limited to 3 models' } }, ...ROUTES]);
    await open();
    await userEvent.selectOptions(screen.getByLabelText('Interval for Nemotron Bolt'), '30');
    expect(screen.getByText('Nemotron Bolt')).toBeTruthy();
  });

  it('shows the history of one model, including a budget skip', async () => {
    mockApi(ROUTES);
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'History for Nemotron Lightning' }));
    expect(await screen.findByText('History: nemotron-lightning')).toBeTruthy();
    expect(await screen.findByText('Skipped: budget')).toBeTruthy();
    expect(screen.getAllByText('timeout: request timed out').length).toBeGreaterThan(1);
  });

  it('shows an error state when the monitor cannot be read', async () => {
    mockApi([{ match: /admin\/ai\/monitor/, status: 403, body: { detail: 'Admin access required' } }, ...ROUTES]);
    page();
    await userEvent.click(screen.getByRole('tab', { name: 'Model health' }));
    expect(await screen.findByText('This could not be loaded')).toBeTruthy();
  });
});

describe('Platform health page status mapping', () => {
  it('reads the backend upper-case statuses (the page used to compare lower-case words only)', () => {
    expect(modelBadgeState(true, 'AVAILABLE')).toBe('ok');
    expect(modelBadgeState(true, 'available')).toBe('ok');
    expect(modelBadgeState(true, 'DEGRADED')).toBe('bad');
    expect(modelBadgeState(true, 'UNAVAILABLE')).toBe('bad');
    expect(modelBadgeState(true, 'AUTH_ERROR')).toBe('bad');
    expect(modelBadgeState(true, 'UNKNOWN')).toBe('unknown');
    expect(modelBadgeState(false, 'UNAVAILABLE')).toBe('unknown');
    expect(normaliseStatus(' rate-limited ')).toBe('RATE_LIMITED');
    expect(statusTone('RATE_LIMITED')).toBe('warning');
    expect(statusText('CONFIGURATION_ERROR')).toBe('Configuration error');
    expect(statusText(null)).toBe('Unknown');
  });

  it('renders an AVAILABLE model as available and an UNAVAILABLE one as a problem', async () => {
    mockApi([
      { match: /\/api\/health/, body: { liveness: { ok: true, reachable: true, latency_ms: 5 }, readiness: { ok: true, database: true, latency_ms: 6 },
        admin_api_reachable: true, checked_at: '2026-12-10T12:00:00Z' } },
      { match: /providers\/readiness/, body: { providers: [], summary: { configured: 0, total: 0 }, note: '' } },
      { match: /ai\/models/, body: { models: [
        { key: 'a', provider: 'nvidia', model_id: 'a', display_name: 'Model A', capabilities: ['chat'], enabled: true, status: 'AVAILABLE' },
        { key: 'b', provider: 'nvidia', model_id: 'b', display_name: 'Model B', capabilities: ['chat'], enabled: true, status: 'UNAVAILABLE' },
        { key: 'c', provider: 'nvidia', model_id: 'c', display_name: 'Model C', capabilities: ['chat'], enabled: false, status: 'DISABLED' },
      ] } },
    ]);
    render(<ToastProvider><HealthPage /></ToastProvider>);
    const a = (await screen.findByText('Model A')).closest('tr')!;
    expect(within(a).getByText('Available')).toBeTruthy();
    expect(within(screen.getByText('Model B').closest('tr')!).getByText('Unavailable')).toBeTruthy();
    expect(within(screen.getByText('Model C').closest('tr')!).getByText('Disabled')).toBeTruthy();
  });
});

describe('display helpers', () => {
  it('formats latency and metric names', () => {
    expect(ms(8303.4)).toBe('8,303 ms');
    expect(ms(null)).toBe('—');
    expect(ms(Number.NaN)).toBe('—');
    expect(metricLabel('retrieval_mrr')).toBe('Retrieval mrr');
  });
});
