import { useEffect, useMemo, useState } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { api } from '@/src/api/client';
import { listPath, mergeById, nextOffset, type LibraryFilters, type LibraryPage } from '@/src/utils/library';

const DEBOUNCE_MS = 300;

export type LibraryBase = '/scenarios' | '/comparisons' | '/listening' | '/drills';

/** Search, category and level filters plus "load more" paging for /scenarios, /comparisons,
 *  /listening and /drills. categoryParam: the query name of the category filter (genre, focus). */
export function useLibraryList<T extends { id: string }, K extends string>(base: LibraryBase, key: K, categoryParam = 'category') {
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const [level, setLevel] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(search), DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [search]);
  const filters: LibraryFilters = { q: debounced.trim(), category, level };

  type Page = LibraryPage & Record<K, T[]>;
  const q = useInfiniteQuery({
    queryKey: [base.slice(1), filters.q, category, level],
    queryFn: ({ pageParam }) => api<Page>(listPath(base, filters, pageParam, undefined, categoryParam)),
    initialPageParam: 0,
    getNextPageParam: (last: Page, pages: Page[]) => nextOffset(last, pages.map((p) => p[key] ?? [])),
    staleTime: 60_000,
  });
  const pages = useMemo(() => q.data?.pages ?? [], [q.data]);
  const items = useMemo(() => mergeById(pages.map((p) => p[key] ?? [])), [pages, key]);
  const first = pages[0];
  return {
    q, items, first, filters, search, setSearch, category, setCategory, level, setLevel,
    clear: () => { setSearch(''); setDebounced(''); setCategory(null); setLevel(null); },
  };
}
