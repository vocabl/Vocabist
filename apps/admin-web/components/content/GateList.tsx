'use client';

import { CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import { qualityText } from '@/lib/client/format';
import type { Gate } from '@/types/api';

export function GateList({ gate }: { gate: Gate | null | undefined }) {
  if (!gate) return <p className="text-sm text-muted">No checks available.</p>;
  return (
    <div className="space-y-3 text-sm">
      <p className={`flex items-center gap-2 font-medium ${gate.ready ? 'text-success' : 'text-danger'}`}>
        {gate.ready ? <CheckCircle2 className="h-4 w-4" aria-hidden /> : <XCircle className="h-4 w-4" aria-hidden />}
        {gate.ready ? 'Passes the publish checks' : `${gate.blocking.length} blocking problem${gate.blocking.length === 1 ? '' : 's'}`}
      </p>
      {gate.blocking.length ? <ul className="space-y-1">{gate.blocking.map((b) => (
        <li key={b.code} className="flex gap-2"><XCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden />
          <span><span className="font-medium">{qualityText(b.code)}</span>{b.message ? <span className="text-muted">: {b.message}</span> : null}</span></li>
      ))}</ul> : null}
      {gate.warnings.length ? <ul className="space-y-1">{gate.warnings.map((b) => (
        <li key={b.code} className="flex gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
          <span className="text-ink-2">{qualityText(b.code)}</span></li>
      ))}</ul> : null}
    </div>
  );
}
