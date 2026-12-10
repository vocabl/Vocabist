'use client';

import Link from 'next/link';
import type { ReactNode } from 'react';
import { ChevronLeft, ChevronRight, ChevronRight as Sep, Search } from 'lucide-react';
import { Button, cx, Input } from './primitives';
import { num } from '@/lib/client/format';

export type Column<T> = { key: string; header: string; cell: (row: T) => ReactNode; className?: string; hideOnMobile?: boolean };

export function DataTable<T>({ columns, rows, rowKey, onRowClick, caption }: {
  columns: Column<T>[]; rows: T[]; rowKey: (r: T) => string; onRowClick?: (r: T) => void; caption: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="border-b border-border bg-surface text-xs uppercase tracking-wide text-muted">
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={cx('px-5 py-3 font-medium', c.hideOnMobile && 'hidden md:table-cell', c.className)}>{c.header}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((r) => (
            <tr key={rowKey(r)} onClick={onRowClick ? () => onRowClick(r) : undefined}
              onKeyDown={onRowClick ? (e) => { if (e.key === 'Enter') onRowClick(r); } : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              className={cx(onRowClick && 'cursor-pointer hover:bg-surface-3/60 focus:bg-surface-3/60')}>
              {columns.map((c) => (
                <td key={c.key} className={cx('px-5 py-3 align-top text-ink-2', c.hideOnMobile && 'hidden md:table-cell', c.className)}>{c.cell(r)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Pagination({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (total <= limit) return total ? <p className="px-5 py-3 text-xs text-muted">{num(total)} {total === 1 ? 'item' : 'items'}</p> : null;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  return (
    <nav className="flex items-center justify-between gap-3 border-t border-border px-5 py-3 text-sm" aria-label="Pagination">
      <span className="text-muted">{num(offset + 1)}–{num(Math.min(total, offset + limit))} of {num(total)}</span>
      <div className="flex items-center gap-2">
        <Button variant="secondary" size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}
          icon={<ChevronLeft className="h-4 w-4" aria-hidden />} aria-label="Previous page">Previous</Button>
        <span className="tabular-nums text-muted" aria-current="page">Page {page} of {pages}</span>
        <Button variant="secondary" size="sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}
          aria-label="Next page">Next<ChevronRight className="h-4 w-4" aria-hidden /></Button>
      </div>
    </nav>
  );
}

export type Crumb = { label: string; href?: string };

export function PageHeader({ title, description, crumbs = [], actions }: { title: string; description?: string; crumbs?: Crumb[]; actions?: ReactNode }) {
  return (
    <div className="mb-6 space-y-3">
      {crumbs.length ? (
        <nav aria-label="Breadcrumb">
          <ol className="flex flex-wrap items-center gap-1 text-xs text-muted">
            {crumbs.map((c, i) => (
              <li key={`${c.label}-${i}`} className="flex items-center gap-1">
                {i > 0 ? <Sep className="h-3 w-3" aria-hidden /> : null}
                {c.href ? <Link href={c.href} className="hover:text-ink hover:underline">{c.label}</Link>
                  : <span aria-current="page" className="text-ink-2">{c.label}</span>}
              </li>
            ))}
          </ol>
        </nav>
      ) : null}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-semibold leading-tight text-ink md:text-4xl">{title}</h1>
          {description ? <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
      </div>
    </div>
  );
}

export function StatCard({ label, value, hint, icon, tone }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: 'accent' }) {
  return (
    <div className="rounded-2xl border border-border bg-surface-2 p-5 shadow-card">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
        {icon ? <span className={tone === 'accent' ? 'text-accent' : 'text-brand'}>{icon}</span> : null}
      </div>
      <div className="mt-2 font-display text-3xl font-semibold tabular-nums text-ink">{value}</div>
      {hint ? <div className="mt-1 text-xs text-muted">{hint}</div> : null}
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder, label }: { value: string; onChange: (v: string) => void; placeholder: string; label: string }) {
  return (
    <div className="relative w-full sm:max-w-xs">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden />
      <Input type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={label} className="pl-9" />
    </div>
  );
}

export function Tabs<K extends string>({ tabs, value, onChange, label }: { tabs: { key: K; label: string; count?: number }[]; value: K;
  onChange: (k: K) => void; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="mb-4 flex flex-wrap gap-1 rounded-xl border border-border bg-surface-2 p-1">
      {tabs.map((t) => (
        <button key={t.key} type="button" role="tab" aria-selected={value === t.key} onClick={() => onChange(t.key)}
          className={cx('rounded-lg px-3 py-1.5 text-sm font-medium', value === t.key ? 'bg-brand text-on-brand' : 'text-ink-2 hover:bg-surface-3')}>
          {t.label}{typeof t.count === 'number' ? <span className="ml-1.5 tabular-nums opacity-75">{num(t.count)}</span> : null}
        </button>
      ))}
    </div>
  );
}

/** Keys / values as a definition list (detail pages). */
export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs font-medium uppercase tracking-wide text-muted">{k}</dt>
          <dd className="mt-0.5 text-sm text-ink">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  );
}
