import { storage } from '@/src/utils/storage';

/** The student's last few Discover searches, kept on this device only. */
const KEY = 'vocabist.recentSearches';
const MAX = 6;

export async function loadRecentSearches(): Promise<string[]> {
  const list = await storage.getJSON<string[]>(KEY).catch(() => null);
  return Array.isArray(list) ? list.filter((s) => typeof s === 'string').slice(0, MAX) : [];
}

export async function addRecentSearch(q: string): Promise<string[]> {
  const term = q.trim();
  const current = await loadRecentSearches();
  if (term.length < 2) return current;
  const next = [term, ...current.filter((s) => s.toLowerCase() !== term.toLowerCase())].slice(0, MAX);
  await storage.setJSON(KEY, next).catch(() => {});
  return next;
}

export async function clearRecentSearches(): Promise<void> {
  await storage.removeItem(KEY).catch(() => {});
}
