/**
 * Regional English notes for a word (from GET /api/words/{id} -> `regional`). Pure.
 * Spelling variants are the same word; vocabulary pairs are different words understood by
 * both. Neither is presented as a mistake. Only forms the server sent are shown.
 */
import type { EnglishVariant } from './preferences';

type Region = 'american' | 'british' | 'canadian' | 'australian';
export type RegionalEntry = { kind: 'spelling' | 'vocabulary'; forms: Partial<Record<Region, string>>; note: string | null };
export type Regional = { entries: RegionalEntry[] } | null | undefined;

export type RegionalLine = { region: Region; label: string; form: string; isYours: boolean };
export type RegionalBlock = { kind: RegionalEntry['kind']; title: string; lines: RegionalLine[]; note: string | null };

const LABEL: Record<Region, string> = {
  american: 'American English', british: 'British English', canadian: 'Canadian English', australian: 'Australian English',
};
const ORDER: Region[] = ['american', 'british', 'canadian', 'australian'];

export function regionalBlocks(r: Regional, variant: EnglishVariant): RegionalBlock[] {
  if (!r || !Array.isArray(r.entries)) return [];
  const blocks: RegionalBlock[] = [];
  for (const e of r.entries) {
    if (!e || (e.kind !== 'spelling' && e.kind !== 'vocabulary') || !e.forms) continue;
    const lines = ORDER.filter((reg) => typeof e.forms[reg] === 'string' && e.forms[reg])
      .map((reg) => ({ region: reg, label: LABEL[reg], form: e.forms[reg] as string, isYours: reg === variant }));
    if (lines.length < 2) continue;      // a note needs at least two varieties to compare
    blocks.push({
      kind: e.kind,
      title: e.kind === 'spelling' ? 'Spelling differs by region' : 'A different word in another region',
      lines,
      note: e.note ?? null,
    });
  }
  return blocks;
}
