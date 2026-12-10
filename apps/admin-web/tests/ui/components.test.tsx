import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { EmptyState, ErrorState, NotAvailable, LoadingRows } from '@/components/ui/states';
import { ConfirmDialog } from '@/components/ui/Dialog';
import { Pagination } from '@/components/ui/data';
import { ApiError } from '@/lib/client/api';

describe('states', () => {
  it('empty, error with retry, not-available and loading', async () => {
    const retry = vi.fn();
    render(<>
      <EmptyState title="Nothing is waiting for review" />
      <ErrorState error={new ApiError(502, 'backend_unavailable', 'The Vocabist API could not be reached.')} onRetry={retry} />
      <NotAvailable reason="Needs a backend endpoint." />
      <LoadingRows rows={2} />
    </>);
    expect(screen.getByText('Nothing is waiting for review')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toContain('could not be reached');
    await userEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(retry).toHaveBeenCalledOnce();
    expect(screen.getByTestId('not-available').textContent).toContain('Not available.');
    expect(screen.getByTestId('loading-rows')).toBeTruthy();
  });
});

describe('confirm dialog', () => {
  it('is a labelled modal; Escape closes; confirm can be disabled', async () => {
    const close = vi.fn();
    const confirm = vi.fn();
    const { rerender } = render(<ConfirmDialog open onClose={close} onConfirm={confirm} title="Reject this item?" confirmLabel="Reject" danger confirmDisabled />);
    const dialog = screen.getByRole('dialog', { name: 'Reject this item?' });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect((screen.getByRole('button', { name: 'Reject' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(close).toHaveBeenCalled();
    rerender(<ConfirmDialog open onClose={close} onConfirm={confirm} title="Reject this item?" confirmLabel="Reject" />);
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }));
    expect(confirm).toHaveBeenCalledOnce();
  });
});

describe('pagination', () => {
  it('moves by page and disables the ends', async () => {
    const onChange = vi.fn();
    render(<Pagination offset={0} limit={25} total={60} onChange={onChange} />);
    expect(screen.getByText('1–25 of 60')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Previous page' }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(onChange).toHaveBeenCalledWith(25);
  });
});

describe('dialog focus', () => {
  it('keeps focus in the field while typing (re-renders do not move it)', async () => {
    const { useState } = await import('react');
    function Harness() {
      const [v, setV] = useState('');
      return (
        <ConfirmDialog open onClose={() => {}} onConfirm={() => {}} title="Reason" confirmLabel="OK">
          <label htmlFor="r">Why</label><textarea id="r" value={v} onChange={(e) => setV(e.target.value)} />
        </ConfirmDialog>
      );
    }
    render(<Harness />);
    const field = screen.getByLabelText('Why') as HTMLTextAreaElement;
    await userEvent.click(field);
    await userEvent.type(field, 'two words here');
    expect(field.value).toBe('two words here');
    expect(document.activeElement).toBe(field);
  });
});
