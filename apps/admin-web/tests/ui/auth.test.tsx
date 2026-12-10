import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { router } from './setup';
import { mockApi } from './helpers';
import { LoginForm } from '@/components/auth/LoginForm';

async function fill(email: string, password: string) {
  await userEvent.type(screen.getByLabelText('Email'), email);
  await userEvent.type(screen.getByLabelText('Password'), password);
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
}

describe('login form', () => {
  it('validates before sending anything', async () => {
    const calls = mockApi([]);
    render(<LoginForm next="/" notice={null} />);
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Enter your email address.')).toBeTruthy();
    expect(screen.getByText('Enter your password.')).toBeTruthy();
    expect(calls.length).toBe(0);
  });

  it('signs in through this site (never the backend) and goes to next', async () => {
    document.cookie = 'vx_csrf=abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ';
    const calls = mockApi([{ match: /\/api\/auth\/login$/, method: 'POST', body: { ok: true, email: 'admin@x' } }]);
    render(<LoginForm next="/vocabulary" notice={null} />);
    await fill('admin@x.test', 'secret');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/vocabulary'));
    expect(calls[0]!.url).toBe('/api/auth/login');
    expect(calls[0]!.body).toEqual({ email: 'admin@x.test', password: 'secret' });
    expect(calls[0]!.headers.get('x-vocabist-csrf')).toBe('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ');
    expect(window.localStorage.length).toBe(0);                // nothing kept in browser storage
  });

  it('shows the failure message; a non-admin goes to /unauthorized', async () => {
    mockApi([{ match: /login/, status: 401, body: { error: 'invalid_credentials', message: 'Invalid email or password.' } }]);
    const { unmount } = render(<LoginForm next="/" notice={null} />);
    await fill('admin@x.test', 'wrong');
    expect((await screen.findByRole('alert')).textContent).toBe('Invalid email or password.');
    unmount();
    mockApi([{ match: /login/, status: 403, body: { error: 'not_admin', message: 'This account does not have administrator access.' } }]);
    render(<LoginForm next="/" notice={null} />);
    await fill('learner@x.test', 'pw');
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/unauthorized'));
  });

  it('shows the session-expired notice', () => {
    mockApi([]);
    render(<LoginForm next="/" notice="Your session has ended. Sign in again." />);
    expect(screen.getByRole('status').textContent).toContain('session has ended');
  });
});
