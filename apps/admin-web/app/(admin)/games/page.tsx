'use client';

import { useState } from 'react';
import { Badge, Button, Card, Checkbox, Field, Input, Select } from '@/components/ui/primitives';
import { DataTable, PageHeader, StatCard, Tabs, type Column } from '@/components/ui/data';
import { ErrorState, NotAvailable } from '@/components/ui/states';
import { Async, rangeQuery } from '@/components/admin2/common';
import { useAdmin } from '@/components/shell/AdminContext';
import { useApi } from '@/hooks/useApi';
import { ApiError, adminGet } from '@/lib/client/api';
import { num, titleCase } from '@/lib/client/format';
import type { GameInfo, GuessImageAsset, Metrics } from '@/types/admin2';

type Tab = 'catalogue' | 'images' | 'hunt';

export default function GamesPage() {
  const { can } = useAdmin();
  const [tab, setTab] = useState<Tab>('catalogue');
  const cat = useApi(can('games.read') ? 'games:cat' : null, (s) => adminGet<{ games: GameInfo[]; xp_policy: { note: string } }>('games/catalogue', undefined, s));
  const health = useApi(can('games.read') ? 'games:health' : null, (s) => adminGet<{ word_source: string; games: { game_id: string; ok: boolean; items?: number; error?: string }[] }>('games/health', undefined, s));
  const q = rangeQuery(30);
  const m = useApi('games:metrics', (s) => adminGet<Metrics>('metrics', q, s));
  const [issuesOnly, setIssuesOnly] = useState(false);
  const images = useApi(tab === 'images' ? `games:img:${issuesOnly}` : null, (s) => adminGet<{ asset_count: number; with_issues: number; assets: GuessImageAsset[] }>('games/guess-image', { issues_only: issuesOnly }, s));
  const [day, setDay] = useState(new Date().toISOString().slice(0, 10));
  const [difficulty, setDifficulty] = useState('medium');
  const [preview, setPreview] = useState<{ payload: unknown; answer_key: unknown } | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  const runPreview = async () => {
    setLoadingPreview(true);
    setPreviewError(null);
    try { setPreview(await adminGet('games/daily-treasure-hunt/preview', { date: day, difficulty })); }
    catch (e) { setPreviewError(e instanceof ApiError ? e.message : 'The preview failed.'); }
    finally { setLoadingPreview(false); }
  };

  const healthOf = (id: string) => health.data?.games.find((g) => g.game_id === id);
  const gcols: Column<GameInfo>[] = [
    { key: 'n', header: 'Game', cell: (g) => (<div><p className="font-medium text-ink">{g.name}</p><p className="text-xs text-muted">{g.tagline}</p></div>) },
    { key: 'c', header: 'Category', hideOnMobile: true, cell: (g) => g.category },
    { key: 'a', header: 'Availability', cell: (g) => <Badge tone={g.availability === 'available' ? 'success' : 'neutral'}>{titleCase(g.availability)}</Badge> },
    { key: 'p', header: 'Sessions (30 days)', cell: (g) => (m.data?.games.by_game ? num(m.data.games.by_game[g.id] ?? 0) : '—') },
    { key: 'h', header: 'Health', cell: (g) => { const h = healthOf(g.id); return !h ? '—' : h.ok ? <Badge tone="success">Builds</Badge> : <Badge tone="danger">{h.error ?? 'Fails'}</Badge>; } },
  ];
  const icols: Column<GuessImageAsset>[] = [
    { key: 'h', header: 'Word', cell: (a) => <span className="font-medium text-ink">{a.headword}</span> },
    { key: 'l', header: 'Licence', cell: (a) => a.licence_url ? <a className="text-brand hover:underline" href={a.licence_url} rel="noreferrer noopener" target="_blank">{a.licence}</a> : (a.licence ?? '—') },
    { key: 'at', header: 'Attribution', hideOnMobile: true, cell: (a) => a.attribution ?? '—' },
    { key: 's', header: 'Source', hideOnMobile: true, cell: (a) => a.source_url ? <a className="text-brand hover:underline" href={a.source_url} rel="noreferrer noopener" target="_blank">{titleCase(a.source)}</a> : '—' },
    { key: 'i', header: 'Issues', cell: (a) => a.issues.length ? a.issues.map((i) => <Badge key={i} tone="warning" className="mr-1">{titleCase(i)}</Badge>) : <Badge tone="success">None</Badge> },
  ];

  if (!can('games.read')) return (<><PageHeader title="Games" /><Card><NotAvailable reason="Your role does not include games." /></Card></>);
  return (
    <>
      <PageHeader title="Games" crumbs={[{ label: 'Overview', href: '/' }, { label: 'Games' }]}
        description={cat.data?.xp_policy.note ?? 'Games award no XP and never change review scheduling.'} />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <StatCard label="Sessions (30 days)" value={m.data?.games.available === false ? '—' : num(m.data?.games.sessions)} />
        <StatCard label="Players (30 days)" value={m.data?.games.available === false ? '—' : num(m.data?.games.players)} />
        <StatCard label="Completed" value={m.data?.games.available === false ? '—' : num(m.data?.games.completed)}
          hint={m.data?.games.available === false ? 'Game tables not available (migration 037)' : undefined} />
      </div>
      <Tabs label="Games sections" value={tab} onChange={setTab} tabs={[{ key: 'catalogue', label: 'Catalogue' }, { key: 'images', label: 'Guess the Image assets' },
        { key: 'hunt', label: 'Daily Treasure Hunt' }]} />
      {tab === 'catalogue' ? (
        <Card padded={false}>
          <Async state={cat}>{(d) => <DataTable caption="Game catalogue" columns={gcols} rows={d.games} rowKey={(g) => g.id} />}</Async>
          {health.data ? <p className="px-5 pb-4 text-xs text-muted">Health builds one validated game from {health.data.word_source === 'published_words' ? 'the published words' : 'the fallback word bank'}, in memory. Configuration is defined in code and is read-only here.</p> : null}
        </Card>
      ) : tab === 'images' ? (
        <Card padded={false} title={images.data ? `${num(images.data.asset_count)} assets · ${num(images.data.with_issues)} with issues` : 'Assets'}
          actions={<Checkbox id="issues-only" checked={issuesOnly} onChange={setIssuesOnly} label="Issues only" />}>
          <Async state={images}>{(d) => <DataTable caption="Guess the Image assets" columns={icols} rows={d.assets} rowKey={(a) => a.asset_id} />}</Async>
        </Card>
      ) : (
        <Card title="Preview a day" actions={null}>
          {!can('games.preview') ? <NotAvailable reason="Previewing reveals the answers; your role does not include it." /> : (
            <>
              <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); void runPreview(); }}>
                <Field label="Date (UTC)" htmlFor="dth-date"><Input id="dth-date" type="date" value={day} onChange={(e) => setDay(e.target.value)} /></Field>
                <Field label="Difficulty" htmlFor="dth-diff"><Select id="dth-diff" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
                  {['easy', 'medium', 'hard'].map((d) => <option key={d} value={d}>{titleCase(d)}</option>)}</Select></Field>
                <Button type="submit" loading={loadingPreview}>Preview</Button>
              </form>
              <p className="mt-2 text-xs text-muted">Built in memory: no session, challenge row or XP is created.</p>
              {previewError ? <div className="mt-4"><ErrorState error={new Error(previewError)} /></div> : null}
              {preview ? (
                <div className="mt-4 grid gap-4 lg:grid-cols-2">
                  <div><h3 className="mb-1 text-sm font-semibold">What players see</h3><pre className="max-h-96 overflow-auto rounded-lg bg-surface-3 p-3 text-xs">{JSON.stringify(preview.payload, null, 2)}</pre></div>
                  <div><h3 className="mb-1 text-sm font-semibold">Answer key</h3><pre className="max-h-96 overflow-auto rounded-lg bg-surface-3 p-3 text-xs">{JSON.stringify(preview.answer_key, null, 2)}</pre></div>
                </div>) : null}
            </>)}
        </Card>
      )}
    </>
  );
}
