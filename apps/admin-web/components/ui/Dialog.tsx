'use client';

import { useEffect, useId, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { Button } from './primitives';

// Open dialogs, oldest first. Only the newest handles Escape and Tab, so a dialog opened from another one
// (step-up from a reason dialog) works on its own without closing or trapping the one below.
const openStack: symbol[] = [];

/** Modal dialog: focus moves in and is kept inside, Escape closes, focus returns on close. Rendered at the end of
 *  <body>, so a dialog opened later is always above an earlier one. */
export function Dialog({ open, onClose, title, description, children, footer, wide }: {
  open: boolean; onClose: () => void; title: string; description?: ReactNode; children?: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // the latest onClose, without re-running the focus effect on every render (that moved focus
  // away from the field being typed in)
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);
  const titleId = useId();
  const descId = useId();
  useEffect(() => {
    if (!open) return;
    const me = Symbol('dialog');
    openStack.push(me);
    const previous = document.activeElement as HTMLElement | null;
    const node = ref.current;
    const focusables = () => Array.from(node?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) ?? []);
    (focusables()[0] ?? node)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (openStack[openStack.length - 1] !== me) return;
      if (e.key === 'Escape') { e.preventDefault(); closeRef.current(); return; }
      if (e.key !== 'Tab') return;
      const f = focusables();
      if (!f.length) return;
      const first = f[0]!;
      const last = f[f.length - 1]!;
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      const i = openStack.indexOf(me);
      if (i >= 0) openStack.splice(i, 1);
      previous?.focus?.();
    };
  }, [open]);
  if (!open) return null;
  const node = (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-brand/40 backdrop-blur-[1px]" onClick={onClose} aria-hidden />
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={description ? descId : undefined} tabIndex={-1}
        className={`relative w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} max-h-[90vh] overflow-y-auto rounded-2xl border border-border bg-surface-2 shadow-xl`}>
        <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
          <div>
            <h2 id={titleId} className="font-display text-xl font-semibold text-ink">{title}</h2>
            {description ? <div id={descId} className="mt-1 text-sm text-muted">{description}</div> : null}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1 text-muted hover:bg-surface-3"><X className="h-5 w-5" /></button>
        </div>
        {children ? <div className="space-y-4 px-5 py-4">{children}</div> : null}
        {footer ? <div className="flex flex-wrap justify-end gap-2 border-t border-border px-5 py-3">{footer}</div> : null}
      </div>
    </div>
  );
  return typeof document === 'undefined' ? node : createPortal(node, document.body);
}

/** Confirmation for anything that changes production content. */
export function ConfirmDialog({ open, onClose, onConfirm, title, description, confirmLabel, danger, busy, children, confirmDisabled }: {
  open: boolean; onClose: () => void; onConfirm: () => void; title: string; description?: ReactNode; confirmLabel: string;
  danger?: boolean; busy?: boolean; children?: ReactNode; confirmDisabled?: boolean;
}) {
  return (
    <Dialog open={open} onClose={busy ? () => {} : onClose} title={title} description={description}
      footer={<>
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm} loading={busy} disabled={confirmDisabled}>{confirmLabel}</Button>
      </>}>
      {children}
    </Dialog>
  );
}
