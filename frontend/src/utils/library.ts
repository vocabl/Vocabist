// Real-world English and Easily Confused Words lists: query strings, paging and honest
// empty states. Pure (tests/library.test.mjs); the screens render what these return.

export const LIBRARY_PAGE = 20;
export const CEFR_LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'] as const;

export type LibraryFilters = { q?: string; category?: string | null; level?: string | null };
export type CategoryFacet = { slug: string; name: string; count?: number };
export type LibraryPage = {
  available?: boolean; total?: number; offset?: number; has_more?: boolean;
  categories?: CategoryFacet[]; levels?: Record<string, number>;
};

/** "/comparisons?limit=20&offset=0&q=lie&category=verbs&level=B1" (empty filters left out).
 *  categoryParam: the name the list uses for its category filter (/listening: genre, /drills: focus). */
export function listPath(base: string, f: LibraryFilters, offset: number, limit = LIBRARY_PAGE, categoryParam = 'category'): string {
  const sp = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const q = (f.q ?? '').trim().slice(0, 80);
  if (q) sp.set('q', q);
  if (f.category) sp.set(categoryParam, f.category);
  if (f.level) sp.set('level', f.level);
  return `${base}?${sp.toString()}`;
}

/** Next offset for useInfiniteQuery, or undefined when every match is loaded. */
export function nextOffset<T>(last: LibraryPage, pages: T[][]): number | undefined {
  const loaded = pages.reduce((n, p) => n + p.length, 0);
  const lastLen = pages.length ? pages[pages.length - 1].length : 0;
  const total = typeof last.total === 'number' ? last.total : loaded;
  return loaded < total && lastLen > 0 ? loaded : undefined;
}

/** Pages joined, first occurrence of each id kept (rows can shift between pages). */
export function mergeById<T extends { id: string }>(pages: T[][]): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const page of pages) for (const r of page) if (!seen.has(r.id)) { seen.add(r.id); out.push(r); }
  return out;
}

export function filtersActive(f: LibraryFilters): boolean {
  return !!((f.q ?? '').trim() || f.category || f.level);
}

/** Levels that have published items, in CEFR order. */
export function levelChips(levels: Record<string, number> | undefined): string[] {
  return CEFR_LEVELS.filter((lv) => (levels?.[lv] ?? 0) > 0);
}

type Kind = 'scenarios' | 'comparisons' | 'listening' | 'drills';
const NOUN: Record<Kind, { many: string; none: string }> = {
  scenarios: { many: 'situations', none: 'No situations published yet' },
  comparisons: { many: 'comparisons', none: 'No comparisons published yet' },
  listening: { many: 'listening exercises', none: 'No listening exercises published yet' },
  drills: { many: 'drills', none: 'No drills published yet' },
};

/** Empty state that says why the list is empty: offline / not available, no match, or nothing published. */
export function emptyCopy(kind: Kind, page: LibraryPage | undefined, f: LibraryFilters): { title: string; description: string } {
  const n = NOUN[kind];
  if (page && page.available === false) {
    return { title: `${n.many[0].toUpperCase()}${n.many.slice(1)} are not available yet`,
      description: 'This part of the app is still being set up. Please check again later.' };
  }
  if (filtersActive(f)) {
    return { title: 'No matches', description: `No published ${n.many} match these filters. Try another word or clear the filters.` };
  }
  return { title: n.none, description: `New ${n.many} appear here after an editor has reviewed them.` };
}

/** "Showing 20 of 155" */
export function countLine(shown: number, total: number | undefined): string {
  if (!total) return '';
  return shown >= total ? `${total} ${total === 1 ? 'item' : 'items'}` : `Showing ${shown} of ${total}`;
}
