import React, { useState } from 'react';
import { Platform, Pressable, TextInput, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { useToast } from '@/src/components/Toast';
import { API, api, loadToken } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';

type PreviewCandidate = {
  headword: string;
  normalized_key: string;
  is_duplicate: boolean;
  is_canonical: boolean;
  canonical_definition?: string | null;
};

type ImportPreview = {
  job_id: string;
  source_type: 'text' | 'csv';
  total_candidates: number;
  duplicate_count: number;
  invalid_count: number;
  candidates: PreviewCandidate[];
};

export default function PersonalLibraryImportScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();

  const [sourceType, setSourceType] = useState<'text' | 'csv'>('text');
  const [content, setContent] = useState('');
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);

  const runPreview = async () => {
    if (!content.trim()) return;
    setBusy(true);
    try {
      const res = await api<ImportPreview>('/library/import/preview', {
        method: 'POST',
        body: { source_type: sourceType, content },
      });
      setPreview(res);
      setSelected(new Set(res.candidates.filter((c) => !c.is_duplicate).map((c) => c.normalized_key)));
      toast.show(`Found ${res.total_candidates} candidates`, 'info');
    } catch {
      toast.show('Could not parse import input', 'error');
    } finally {
      setBusy(false);
    }
  };

  const confirmImport = async () => {
    if (!preview) return;
    setBusy(true);
    try {
      const res = await api<{ imported_count: number; skipped_duplicates: number }>('/library/import/confirm', {
        method: 'POST',
        body: { job_id: preview.job_id, selected_keys: Array.from(selected) },
      });
      qc.invalidateQueries({ queryKey: ['library'] });
      toast.show(`Imported ${res.imported_count} words`, 'success');
      setPreview(null);
      setContent('');
    } catch {
      toast.show('Could not confirm import', 'error');
    } finally {
      setBusy(false);
    }
  };

  const toggleKey = (k: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });
  };

  const exportCsv = async () => {
    try {
      if (Platform.OS !== 'web' || typeof document === 'undefined') {
        toast.show('CSV file download is currently available on web. Use the web app to save your CSV.', 'info');
        return;
      }
      const token = await loadToken();
      const res = await fetch(`${API}/library/export`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const text = await res.text();
      if (!text.trim()) throw new Error('empty');
      const blob = new Blob([text], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'vocabist-personal-library.csv';
      a.click();
      URL.revokeObjectURL(url);
      toast.show('Export downloaded (CSV formula-safe)', 'success');
    } catch {
      toast.show('Could not export CSV', 'error');
    }
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 12 }]} testID="library-import-screen">
      <View style={styles.topBar}>
        <Pressable onPress={() => router.back()} style={{ padding: 4 }} accessibilityLabel="Go back">
          <Icon name="arrow-left" size={22} color={colors.onSurface} />
        </Pressable>
        <AppText size={17} weight="semibold" color={colors.onSurface} style={{ flex: 1 }}>
          Import & Export
        </AppText>
      </View>

      <ScrollView contentContainerStyle={styles.body}>
        <View style={styles.card}>
          <AppText variant="overline" color={colors.accent}>Import Vocabulary (Private)</AppText>
          <AppText size={12} color={colors.muted}>
            Paste words, paragraphs, or CSV (`word,meaning,notes,example,mnemonic,tags`). Max 64 KB / 200 entries. Imported content stays private and never modifies canonical Word DNA.
          </AppText>
          <View style={{ flexDirection: 'row', gap: 8 }}>
            {(['text', 'csv'] as const).map((k) => (
              <Pressable key={k} onPress={() => { setSourceType(k); setPreview(null); }} style={[styles.chip, sourceType === k && styles.chipActive]}>
                <AppText size={12} color={sourceType === k ? colors.surface : colors.onSurface}>
                  {k === 'text' ? 'Text / List' : 'CSV'}
                </AppText>
              </Pressable>
            ))}
          </View>
          <TextInput
            value={content}
            onChangeText={(txt) => { setContent(txt); if (preview) setPreview(null); }}
            multiline
            placeholder={
              sourceType === 'csv'
                ? 'word,meaning,notes\nlucid,clear and easy to understand,exam word'
                : 'Paste words separated by commas, lines, or a paragraph…'
            }
            placeholderTextColor={colors.muted}
            style={[styles.input, { minHeight: 120 }]}
            testID="library-import-input"
          />
          <Button label={busy ? 'Checking…' : 'Preview import'} size="md" loading={busy} disabled={busy || !content.trim()} onPress={runPreview} testID="library-import-preview-btn" />
        </View>

        {preview ? (
          <View style={styles.card}>
            <AppText variant="overline" color={colors.muted}>Preview</AppText>
            <AppText size={13} color={colors.onSurface}>
              {preview.total_candidates} found · {preview.duplicate_count} duplicates · {preview.invalid_count} invalid
            </AppText>
            <View style={{ gap: 6 }}>
              {preview.candidates.map((c) => {
                const picked = selected.has(c.normalized_key);
                return (
                  <Pressable
                    key={c.normalized_key}
                    onPress={() => toggleKey(c.normalized_key)}
                    style={[styles.row, picked && styles.rowPicked]}
                  >
                    <Icon name={picked ? 'checkbox-marked' : 'checkbox-blank-outline'} size={18} color={picked ? colors.brand : colors.muted} />
                    <View style={{ flex: 1 }}>
                      <AppText size={14} weight="medium" color={colors.onSurface}>
                        {c.headword} {c.is_duplicate ? '(duplicate)' : c.is_canonical ? '· Word DNA match' : ''}
                      </AppText>
                      {c.canonical_definition ? (
                        <AppText size={11} color={colors.muted} numberOfLines={1}>{c.canonical_definition}</AppText>
                      ) : null}
                    </View>
                  </Pressable>
                );
              })}
            </View>
            <Button
              label={`Confirm import (${selected.size})`}
              size="md"
              loading={busy}
              disabled={busy || selected.size === 0}
              onPress={confirmImport}
              testID="library-import-confirm-btn"
            />
          </View>
        ) : null}

        <View style={styles.card}>
          <AppText variant="overline" color={colors.muted}>Export Library</AppText>
          <AppText size={12} color={colors.muted}>
            Download your personal vocabulary as RFC 4180 CSV with formula-injection protection.
          </AppText>
          <Button label="Export CSV" variant="secondary" icon="download-outline" size="md" onPress={exportCsv} testID="library-export-btn" />
        </View>
      </ScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 10,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 32, gap: 14,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  card: {
    padding: 14, borderRadius: 14, gap: 8,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  input: {
    borderWidth: 1, borderColor: t.colors.border, borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 10,
    color: t.colors.onSurface, backgroundColor: t.colors.surface, fontSize: 14,
    textAlignVertical: 'top',
  },
  chip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
  chipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: 8,
    padding: 10, borderRadius: 10, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
  rowPicked: { borderColor: t.colors.brand },
}));
