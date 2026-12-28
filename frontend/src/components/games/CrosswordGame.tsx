import React, { useMemo, useRef, useState } from 'react';
import { Pressable, TextInput, View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { GameFeedbackBanner } from './GameChrome';
import type { AttemptResult } from '@/src/utils/games';

type CrosswordEntry = {
  item_id: string;
  number: number;
  word_id: string;
  clue: string;
  part_of_speech?: string | null;
  length: number;
  row: number;
  col: number;
  direction: 'across' | 'down';
};

export function CrosswordGame({
  rows,
  cols,
  activeCells,
  entries,
  paused,
  onAttempt,
  onHint,
  onAllSolved,
}: {
  rows: number;
  cols: number;
  activeCells: string[];
  entries: CrosswordEntry[];
  paused: boolean;
  onAttempt: (itemId: string, answer: string, responseMs: number) => Promise<AttemptResult>;
  onHint: (itemId: string) => Promise<string>;
  onAllSolved: () => void;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [selectedId, setSelectedId] = useState<string>(entries[0]?.item_id ?? '');
  const [draft, setDraft] = useState('');
  const [solved, setSolved] = useState<Record<string, string>>({});
  const [attempted, setAttempted] = useState<Set<string>>(() => new Set());
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error' | 'info'; message: string } | null>(null);
  const startRef = useRef(0);

  React.useEffect(() => {
    startRef.current = Date.now();
  }, []);

  const activeSet = useMemo(() => new Set(activeCells), [activeCells]);
  const selected = entries.find((e) => e.item_id === selectedId) ?? entries[0];

  // Map cell -> letter from solved entries
  const cellLetters = useMemo(() => {
    const map: Record<string, string> = {};
    for (const e of entries) {
      const ans = solved[e.item_id];
      if (!ans) continue;
      for (let i = 0; i < ans.length; i++) {
        const rr = e.row + (e.direction === 'down' ? i : 0);
        const cc = e.col + (e.direction === 'across' ? i : 0);
        map[`${rr},${cc}`] = ans[i];
      }
    }
    return map;
  }, [entries, solved]);

  const cellNumbers = useMemo(() => {
    const map: Record<string, number> = {};
    for (const e of entries) map[`${e.row},${e.col}`] = e.number;
    return map;
  }, [entries]);

  const highlightedCells = useMemo(() => {
    const s = new Set<string>();
    if (!selected) return s;
    for (let i = 0; i < selected.length; i++) {
      const rr = selected.row + (selected.direction === 'down' ? i : 0);
      const cc = selected.col + (selected.direction === 'across' ? i : 0);
      s.add(`${rr},${cc}`);
    }
    return s;
  }, [selected]);

  const checkAnswer = async () => {
    if (!selected || paused || attempted.has(selected.item_id) || !draft.trim()) return;
    const elapsed = Math.max(0, Date.now() - startRef.current);
    const res = await onAttempt(selected.item_id, draft.trim(), elapsed);
    const nextAttempted = new Set(attempted);
    nextAttempted.add(selected.item_id);
    setAttempted(nextAttempted);
    if (res.expected) {
      setSolved((prev) => ({ ...prev, [selected.item_id]: res.expected!.toUpperCase() }));
    }
    setFeedback(
      res.correct
        ? { tone: 'success', message: `Solved ${selected.number} ${selected.direction}! +${res.score_delta} pts` }
        : { tone: 'error', message: `Revealed answer: ${res.expected ?? ''}` },
    );
    setDraft('');
    startRef.current = Date.now();
    const nextUnsolved = entries.find((e) => !nextAttempted.has(e.item_id));
    if (nextUnsolved) setSelectedId(nextUnsolved.item_id);
    else onAllSolved();
  };

  const askHint = async () => {
    if (!selected || paused) return;
    const text = await onHint(selected.item_id);
    setFeedback({ tone: 'info', message: `Hint (${selected.number} ${selected.direction}): ${text}` });
  };

  const cellSize = cols > 8 ? 28 : 34;

  return (
    <View style={styles.wrap} testID="game-crossword">
      {/* Grid */}
      <View style={styles.gridWrap}>
        {Array.from({ length: rows }).map((_, r) => (
          <View key={r} style={styles.gridRow}>
            {Array.from({ length: cols }).map((__, c) => {
              const key = `${r},${c}`;
              if (!activeSet.has(key)) {
                return <View key={key} style={{ width: cellSize, height: cellSize }} />;
              }
              const isHi = highlightedCells.has(key);
              const num = cellNumbers[key];
              const letter = cellLetters[key] ?? '';
              return (
                <Pressable
                  key={key}
                  onPress={() => {
                    const hit = entries.find((e) => {
                      for (let i = 0; i < e.length; i++) {
                        const rr = e.row + (e.direction === 'down' ? i : 0);
                        const cc = e.col + (e.direction === 'across' ? i : 0);
                        if (rr === r && cc === c) return true;
                      }
                      return false;
                    });
                    if (hit) setSelectedId(hit.item_id);
                  }}
                  style={[
                    styles.cell,
                    { width: cellSize, height: cellSize },
                    isHi && styles.cellHighlight,
                    Boolean(letter) && styles.cellSolved,
                  ]}
                >
                  {num ? <AppText size={8} color={colors.muted} style={styles.cellNum}>{String(num)}</AppText> : null}
                  <AppText weight="semibold" size={14} color={colors.brand}>{letter}</AppText>
                </Pressable>
              );
            })}
          </View>
        ))}
      </View>

      {feedback ? <GameFeedbackBanner tone={feedback.tone} message={feedback.message} /> : null}

      {/* Active clue input */}
      {selected ? (
        <View style={styles.inputCard}>
          <View style={styles.clueHead}>
            <AppText weight="semibold" size={13} color={colors.brand}>
              {`${selected.number} ${selected.direction.toUpperCase()} · ${selected.length} letters`}
            </AppText>
            <Pressable onPress={askHint} style={styles.hintBtn} testID="crossword-hint-button">
              <Icon name="lightbulb-outline" size={14} color={colors.accent} />
              <AppText size={11} weight="medium">Hint</AppText>
            </Pressable>
          </View>
          <AppText size={13} style={{ marginTop: 4 }}>{selected.clue}</AppText>
          <View style={styles.inputRow}>
            <TextInput
              style={styles.textInput}
              value={draft}
              onChangeText={(v) => setDraft(v.replace(/[^A-Za-z]/g, '').toUpperCase())}
              placeholder={`Enter ${selected.length}-letter word`}
              placeholderTextColor={colors.muted}
              autoCapitalize="characters"
              maxLength={selected.length}
              editable={!paused && !attempted.has(selected.item_id)}
              testID="crossword-input"
            />
            <Button
              label="Check"
              size="md"
              onPress={checkAnswer}
              disabled={!draft.trim() || paused || attempted.has(selected.item_id)}
              testID="crossword-submit"
            />
          </View>
        </View>
      ) : null}

      {/* Clue list */}
      <View style={{ gap: 6 }}>
        {entries.map((e) => {
          const isSel = selected?.item_id === e.item_id;
          const isDone = attempted.has(e.item_id);
          return (
            <Pressable
              key={e.item_id}
              onPress={() => setSelectedId(e.item_id)}
              style={[styles.clueRow, isSel && styles.clueRowActive, isDone && styles.clueRowDone]}
              testID={`crossword-clue-${e.item_id}`}
            >
              <AppText weight="semibold" size={12} color={isDone ? colors.success : colors.brand}>
                {`${e.number} ${e.direction === 'across' ? 'Across' : 'Down'} (${e.length})`}
              </AppText>
              <AppText size={12} color={colors.muted} numberOfLines={2}>{e.clue}</AppText>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 12, paddingVertical: t.spacing.md },
  gridWrap: {
    alignSelf: 'center', gap: 2, padding: 8,
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md,
    borderWidth: 1, borderColor: t.colors.border,
  },
  gridRow: { flexDirection: 'row', gap: 2 },
  cell: {
    borderWidth: 1, borderColor: t.colors.borderStrong,
    backgroundColor: t.colors.surface, alignItems: 'center', justifyContent: 'center',
    borderRadius: 4,
  },
  cellHighlight: { backgroundColor: t.colors.warningSoft, borderColor: t.colors.accent },
  cellSolved: { backgroundColor: t.colors.successSoft, borderColor: t.colors.success },
  cellNum: { position: 'absolute', top: 1, left: 2 },
  inputCard: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.md, gap: 6,
  },
  clueHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  hintBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    paddingHorizontal: 8, paddingVertical: 4, borderRadius: 12,
    borderWidth: 1, borderColor: t.colors.border,
  },
  inputRow: { flexDirection: 'row', gap: 8, alignItems: 'center', marginTop: 4 },
  textInput: {
    flex: 1, height: 42, borderWidth: 1, borderColor: t.colors.borderStrong,
    borderRadius: t.radius.sm, paddingHorizontal: 12,
    backgroundColor: t.colors.surface, color: t.colors.onSurface,
    fontSize: 15, letterSpacing: 2,
  },
  clueRow: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, borderRadius: t.radius.sm, padding: 10, gap: 2,
  },
  clueRowActive: { borderColor: t.colors.accent, borderWidth: 2 },
  clueRowDone: { opacity: 0.65 },
}));
