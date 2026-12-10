import { describe, expect, it } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { nav, router } from './setup';
import { mockApi } from './helpers';
import { ReviewActions } from '@/components/content/ReviewActions';
import { ContentListPage } from '@/components/content/ContentListPage';
import { ToastProvider } from '@/components/ui/Toast';
import Overview from '@/app/(admin)/page';

const wrap = (n: ReactNode) => render(<ToastProvider>{n}</ToastProvider>);

describe('review actions', () => {
  it('AI-written content cannot be published without "I reviewed this"; gate problems are shown', async () => {
    const calls = mockApi([{ match: /publish$/, method: 'POST', status: 400,
      body: { detail: { message: 'This scenario is not ready to publish', readiness: { blocking: [{ code: 'FEW_QUESTION_TYPES' }] } } } }]);
    wrap(<ReviewActions kind="scenario" id="lib-a" status="REVIEW" provenance="AI_GENERATED" onDone={() => {}} />);
    await userEvent.click(screen.getByRole('button', { name: 'Review and publish' }));
    const publish = screen.getByRole('button', { name: 'Publish' }) as HTMLButtonElement;
    expect(publish.disabled).toBe(true);
    await userEvent.click(screen.getByLabelText(/I reviewed this AI-written content/));
    await userEvent.click(publish);
    expect(await screen.findByText('Too few question types')).toBeTruthy();
    expect(calls[0]!.url).toBe('/api/proxy/admin/scenarios/lib-a/publish');
    expect(calls[0]!.body).toEqual({ reviewed: true });
  });

  it('reject needs a reason and archives through the backend', async () => {
    const calls = mockApi([{ match: /archive$/, method: 'POST', body: {} }]);
    let done = 0;
    wrap(<ReviewActions kind="comparison" id="lib-b" status="REVIEW" provenance="AI_GENERATED" onDone={() => { done += 1; }} />);
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }));
    const confirm = screen.getAllByRole('button', { name: 'Reject' }).at(-1) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    await userEvent.type(screen.getByLabelText('Reason'), 'Unnatural English');
    await userEvent.click(confirm);
    await waitFor(() => expect(done).toBe(1));
    expect(calls[0]!.url).toBe('/api/proxy/admin/comparisons/lib-b/archive');
    expect(calls[0]!.body).toEqual({ reason: 'Unnatural English' });
  });

  it('published items offer no Publish button', () => {
    mockApi([]);
    wrap(<ReviewActions kind="word" id="w" status="PUBLISHED" provenance="CURATED" onDone={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Review and publish' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Unpublish (archive)' })).toBeTruthy();
  });
});

describe('content list', () => {
  const scenarios = [
    { id: 's1', title: 'At the pharmacy', category: 'health', category_label: 'Healthcare', level: 'B1', objective: 'Ask for medicine',
      status: 'REVIEW', provenance: 'AI_GENERATED', quality: { blocking: ['AI_NOT_REVIEWED'], warnings: [] } },
    { id: 's2', title: 'Ordering coffee', category: 'dining', category_label: 'Restaurants and food', level: 'A2', objective: 'Order a drink',
      status: 'PUBLISHED', provenance: 'CURATED', quality: { blocking: [], warnings: [] } },
  ];

  it('filters by status from the URL and by search; empty state when nothing matches', async () => {
    mockApi([{ match: /admin\/scenarios$/, body: { scenarios, total: 2 } }]);
    nav.params = new URLSearchParams('status=REVIEW');
    wrap(<ContentListPage kind="scenarios" />);
    expect(await screen.findByText('At the pharmacy')).toBeTruthy();
    expect(screen.queryByText('Ordering coffee')).toBeNull();
    await userEvent.click(screen.getByRole('tab', { name: /All/ }));
    expect(await screen.findByText('Ordering coffee')).toBeTruthy();
    await userEvent.type(screen.getByLabelText('Search situations'), 'zzz');
    expect(await screen.findByText('No matching situations')).toBeTruthy();
    nav.params = new URLSearchParams();
  });

  it('opens a detail page on row click', async () => {
    mockApi([{ match: /admin\/scenarios$/, body: { scenarios, total: 2 } }]);
    wrap(<ContentListPage kind="scenarios" />);
    await userEvent.click(await screen.findByText('Ordering coffee'));
    expect(router.push).toHaveBeenCalledWith('/situations/s2');
  });
});

describe('overview', () => {
  it('shows a loading state, then real figures; user metrics are marked not available', async () => {
    mockApi([
      { match: /admin\/dashboard/, body: { vocabulary: { total: 523, published: 20, review: 503, draft: 0, archived: 0, ai_generated: 503 },
        ai: { requests_today: 3, requests_week: 9, success_rate: 100 }, providers: [], jobs: { total: 0, running: 0, completed: 0, partial: 0, failed: 0 },
        nvidia_configured: true } },
      { match: /admin\/scenarios/, body: { scenarios: [], total: 0 } },
      { match: /admin\/comparisons/, body: { comparisons: [], total: 0 } },
      { match: /api\/health/, body: { checked_at: '2026-12-10T00:00:00Z', admin_api_reachable: true, liveness: { reachable: true, ok: true, latency_ms: 40 },
        readiness: { reachable: true, ok: true, latency_ms: 50, database: true, nvidia_configured: true } } },
    ]);
    wrap(<Overview />);
    expect(screen.queryByText('523')).toBeNull();                 // skeletons first
    expect(await screen.findByText('523')).toBeTruthy();
    expect(screen.getAllByTestId('not-available').length).toBe(5);
  });
});
