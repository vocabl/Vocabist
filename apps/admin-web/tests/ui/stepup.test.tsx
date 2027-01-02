import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppShell } from '@/components/shell/AppShell';
import { ToastProvider } from '@/components/ui/Toast';
import { adminSend } from '@/lib/client/api';

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
}

/** The backend: the grant is refused until a step-up succeeds; the step-up checks the password. */
function backend() {
  let stepped = false;
  const calls: { url: string; body: unknown }[] = [];
  globalThis.fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, body });
    if (url.endsWith('/admin/step-up')) {
      if ((body as { password?: string }).password !== 'right') {
        return jsonResponse(403, { error: 'wrong_password', code: 'wrong_password', message: 'That password is not correct.' });
      }
      stepped = true;
      return jsonResponse(200, { step_up_until: '2027-01-01T00:10:00Z' });
    }
    if (url.endsWith('/admin/entitlements/grant')) {
      return stepped ? jsonResponse(200, { status: 'granted' })
        : jsonResponse(403, { error: 'step_up_required', code: 'step_up_required', message: 'Confirm', permission: 'entitlements.grant' });
    }
    return jsonResponse(404, { error: 'not_found' });
  }) as unknown as typeof fetch;
  return calls;
}

function Grant() {
  return <button type="button" onClick={() => { void adminSend('POST', 'entitlements/grant', { user_id: 'u' }).then(() => {
    document.body.dataset.result = 'granted'; }).catch(() => { document.body.dataset.result = 'refused'; }); }}>Grant</button>;
}

function shell(methods: string[]) {
  return render(<ToastProvider><AppShell email="b@vocabist.test" roles={['billing_admin']}
    permissions={['entitlements.grant']} stepUpMethods={methods}><Grant /></AppShell></ToastProvider>);
}

describe('step-up', () => {
  it('asks for the password, shows a wrong password, then retries the refused action once', async () => {
    const calls = backend();
    delete document.body.dataset.result;
    shell(['password']);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    expect(dialog.textContent).toContain('grant Pro');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('That password is not correct.')).toBeTruthy();
    await userEvent.clear(screen.getByLabelText('Password'));
    await userEvent.type(screen.getByLabelText('Password'), 'right');
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(document.body.dataset.result).toBe('granted'));
    expect(calls.filter((c) => c.url.endsWith('/entitlements/grant'))).toHaveLength(2);
    expect(screen.queryByRole('dialog', { name: "Confirm it's you" })).toBeNull();
  });

  it('cancelling leaves the action refused', async () => {
    backend();
    delete document.body.dataset.result;
    shell(['password']);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    await screen.findByRole('dialog', { name: "Confirm it's you" });
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(document.body.dataset.result).toBe('refused'));
  });

  it('a Google-only administrator is told honestly that the web cannot re-authenticate with Google yet', async () => {
    backend();
    shell(['google']);
    await userEvent.click(screen.getByRole('button', { name: 'Grant' }));
    const dialog = await screen.findByRole('dialog', { name: "Confirm it's you" });
    expect(dialog.textContent).toContain('not yet available on this site');
    expect(screen.queryByLabelText('Password')).toBeNull();
  });
});
