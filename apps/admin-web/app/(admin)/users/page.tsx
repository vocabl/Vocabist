'use client';

import Link from 'next/link';
import { useState } from 'react';
import { Card, Badge } from '@/components/ui/primitives';
import { DataTable, PageHeader, Pagination, SearchBox, type Column } from '@/components/ui/data';
import { EmptyState, ErrorState, LoadingRows, NotAvailable } from '@/components/ui/states';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { useDebounced } from '@/hooks/useDebounced';
import { adminGet } from '@/lib/client/api';
import { dateOnly, titleCase } from '@/lib/client/format';
import type { AdminUser, UserList } from '@/types/admin2';

const LIMIT = 25;

export default function UsersPage() {
  const { can } = useAdmin();
  const [q, setQ] = useState('');
  const [offset, setOffset] = useState(0);
  const term = useDebounced(q.trim(), 300);
  const valid = term.length === 0 || term.length >= 3;
  const list = useApi(can('users.read') && valid ? `users:${term}:${offset}` : null,
    (s) => adminGet<UserList>('users', { q: term || undefined, offset, limit: LIMIT }, s));

  const cols: Column<AdminUser>[] = [
    { key: 'u', header: 'Account', cell: (u) => (
      <div><Link href={`/users/${encodeURIComponent(u.user_id)}`} className="font-medium text-ink hover:underline">{u.name || u.email || u.user_id}</Link>
        <p className="text-xs text-muted">{u.email}</p></div>) },
    { key: 'id', header: 'User ID', hideOnMobile: true, cell: (u) => <code className="text-xs">{u.user_id}</code> },
    { key: 'c', header: 'Registered', hideOnMobile: true, cell: (u) => dateOnly(u.created_at) },
    { key: 't', header: 'Plan', cell: (u) => <Badge tone={u.tier === 'pro' ? 'accent' : 'neutral'}>{titleCase(u.tier)}</Badge> },
    { key: 's', header: 'Status', cell: (u) => (u.email_verified === false ? <Badge tone="warning">Email unverified</Badge>
      : <Badge tone="success">Active</Badge>) },
    { key: 'a', header: 'Sign-in', hideOnMobile: true, cell: (u) => u.auth_methods.map(titleCase).join(', ') },
  ];

  if (!can('users.read')) {
    return (<><PageHeader title="Users" /><Card><NotAvailable reason="Your role does not include reading user accounts." /></Card></>);
  }
  return (
    <>
      <PageHeader title="Users" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Users' }]}
        description="Search by user ID, email prefix or name. Passwords, tokens and private conversations are never shown." />
      <Card padded={false}>
        <div className="flex flex-col gap-2 border-b border-border p-4 sm:flex-row sm:items-center sm:justify-between">
          <SearchBox value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="user_…, email or name" label="Search users" />
          {list.data?.email_masked ? <p className="text-xs text-muted">Email addresses are masked for your role.</p> : null}
        </div>
        {!valid ? <p className="p-5 text-sm text-muted">Type at least 3 characters.</p>
          : list.loading && !list.data ? <div className="p-5"><LoadingRows /></div>
          : list.error ? <ErrorState error={list.error} onRetry={list.reload} />
          : list.data && list.data.users.length ? (
            <>
              <DataTable caption="Users" columns={cols} rows={list.data.users} rowKey={(u) => u.user_id} />
              <Pagination offset={offset} limit={LIMIT} total={list.data.total} onChange={setOffset} />
            </>
          ) : <EmptyState title="No matching accounts" />}
      </Card>
    </>
  );
}
