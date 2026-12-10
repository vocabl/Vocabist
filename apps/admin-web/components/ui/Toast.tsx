'use client';

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { CheckCircle2, AlertTriangle, Info, X } from 'lucide-react';

type Kind = 'success' | 'error' | 'info';
type Toast = { id: number; kind: Kind; text: string };
type Ctx = { show: (text: string, kind?: Kind) => void };

const ToastContext = createContext<Ctx>({ show: () => {} });

export function useToast(): Ctx {
  return useContext(ToastContext);
}

let next = 1;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const dismiss = useCallback((id: number) => setItems((l) => l.filter((t) => t.id !== id)), []);
  const show = useCallback((text: string, kind: Kind = 'info') => {
    const id = next++;
    setItems((l) => [...l.slice(-3), { id, kind, text }]);
    setTimeout(() => dismiss(id), kind === 'error' ? 8000 : 4500);
  }, [dismiss]);
  const value = useMemo(() => ({ show }), [show]);
  const icon = { success: CheckCircle2, error: AlertTriangle, info: Info };
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(92vw,380px)] flex-col gap-2" aria-live="polite" aria-relevant="additions">
        {items.map((t) => {
          const I = icon[t.kind];
          return (
            <div key={t.id} role={t.kind === 'error' ? 'alert' : 'status'}
              className="pointer-events-auto flex items-start gap-3 rounded-xl border border-border bg-surface-2 px-4 py-3 text-sm text-ink shadow-lg">
              <I className={`mt-0.5 h-4 w-4 shrink-0 ${t.kind === 'success' ? 'text-success' : t.kind === 'error' ? 'text-danger' : 'text-brand'}`} aria-hidden />
              <span className="flex-1">{t.text}</span>
              <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss" className="text-muted hover:text-ink"><X className="h-4 w-4" /></button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
