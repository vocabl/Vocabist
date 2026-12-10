import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { mockApi } from './helpers';
import AiPlatformPage from '@/app/(admin)/ai/page';
import { ToastProvider } from '@/components/ui/Toast';
import { metricLabel, ms } from '@/lib/client/format';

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

const ROUTES = [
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

describe('display helpers', () => {
  it('formats latency and metric names', () => {
    expect(ms(8303.4)).toBe('8,303 ms');
    expect(ms(null)).toBe('—');
    expect(ms(Number.NaN)).toBe('—');
    expect(metricLabel('retrieval_mrr')).toBe('Retrieval mrr');
  });
});
