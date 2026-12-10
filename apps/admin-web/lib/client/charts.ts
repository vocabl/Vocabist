// Chart data helpers (pure).

/** {name: count} -> [{name, value}] sorted by value (largest first), top `limit`, rest summed as "Other". */
export function toSeries(rec: Record<string, number> | null | undefined, label: (k: string) => string = (k) => k, limit = 10):
  { name: string; value: number }[] {
  const all = Object.entries(rec ?? {})
    .filter(([, v]) => typeof v === 'number' && Number.isFinite(v))
    .map(([k, v]) => ({ name: label(k), value: v }))
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
  if (all.length <= limit) return all;
  const rest = all.slice(limit - 1).reduce((s, x) => s + x.value, 0);
  return [...all.slice(0, limit - 1), { name: 'Other', value: rest }];
}
