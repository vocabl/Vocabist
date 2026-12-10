import { describe, expect, it } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { nav, router } from './setup';
import { mockApi } from './helpers';
import { AppShell } from '@/components/shell/AppShell';
import { ToastProvider } from '@/components/ui/Toast';

const ROUTES = [
  { match: /vocabulary\/review/, body: { total: 4, words: [] } },
  { match: /admin\/scenarios/, body: { scenarios: [{ id: 'a', status: 'REVIEW' }], total: 1 } },
  { match: /admin\/comparisons/, body: { comparisons: [], total: 0 } },
  { match: /api\/auth\/logout/, method: 'POST', body: { ok: true } },
];

function shell() {
  return render(<ToastProvider><AppShell email="admin@vocabist.test"><p>Page body</p></AppShell></ToastProvider>);
}

describe('app shell', () => {
  it('collapses the sidebar and marks the current page', async () => {
    mockApi(ROUTES);
    nav.pathname = '/vocabulary/w1';
    shell();
    const side = screen.getByTestId('sidebar');
    expect(within(side).getByRole('link', { name: 'Vocabulary' }).getAttribute('aria-current')).toBe('page');
    await userEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(side.getAttribute('data-collapsed')).toBe('true');
    await userEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(side.getAttribute('data-collapsed')).toBe('false');
  });

  it('opens and closes the mobile navigation', async () => {
    mockApi(ROUTES);
    nav.pathname = '/';
    shell();
    expect(screen.queryByTestId('mobile-nav')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    const dlg = screen.getByRole('dialog', { name: 'Navigation' });
    expect(within(dlg).getByRole('link', { name: 'Confused words' })).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Close navigation' }));
    expect(screen.queryByTestId('mobile-nav')).toBeNull();
  });

  it('notifications show real review-queue counts', async () => {
    mockApi(ROUTES);
    shell();
    const bell = await screen.findByRole('button', { name: 'Review queue: 5 items' });
    await userEvent.click(bell);
    expect(screen.getByText('Vocabulary awaiting review').parentElement!.textContent).toContain('4');
  });

  it('signs out with a POST and returns to the login page', async () => {
    const calls = mockApi(ROUTES);
    shell();
    await userEvent.click(screen.getByRole('button', { name: /admin@vocabist.test/ }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/login?reason=signed_out'));
    expect(calls.some((c) => c.url === '/api/auth/logout' && c.method === 'POST')).toBe(true);
  });
});
