import React, { useRef, useState } from 'react';
import { View, Pressable, TextInput, ActivityIndicator } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as DocumentPicker from 'expo-document-picker';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { useToast } from '@/src/components/Toast';
import { api, API, ApiError, loadToken } from '@/src/api/client';
import {
  MAX_CHARS, SESSION_MAX, extractErrorMessage, itemLabel, preselect, sessionHref, textProblem, toggleWord,
  type ExtractItem, type ExtractResult,
} from '@/src/utils/learnFromText';
import { ScrollView, KeyboardAwareScrollView } from '@/src/components/Scrollable';

const PDF_TIMEOUT_MS = 60_000;

export default function ImportScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const toast = useToast();

  const [text, setText] = useState('');
  const [loading, setLoading] = useState(false);
  const busy = useRef(false);                           // one extraction at a time (double taps)
  const [error, setError] = useState<{ message: string; retry: () => void } | null>(null);
  const [result, setResult] = useState<ExtractResult | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [focus, setFocus] = useState<ExtractItem | null>(null);

  const applyResult = (r: ExtractResult) => {
    setResult(r);
    setSelected(preselect(r));
    setFocus(null);
  };

  const run = async (work: () => Promise<ExtractResult>, pdf: boolean, retry: () => void) => {
    if (busy.current) return;
    busy.current = true;
    setLoading(true);
    setError(null);
    try {
      applyResult(await work());
    } catch (e) {
      setError({ message: extractErrorMessage(e as { status?: number; network?: boolean; code?: string; message?: string }, pdf), retry });
    } finally {
      busy.current = false;
      setLoading(false);
    }
  };

  const extractText = () => {
    const problem = textProblem(text);
    if (problem) { setError({ message: problem, retry: extractText }); return; }
    run(() => api<ExtractResult>('/extract', { method: 'POST', body: { text }, timeoutMs: 45_000 }), false, extractText);
  };

  const pickPdf = async () => {
    if (busy.current) return;
    let asset: DocumentPicker.DocumentPickerAsset | undefined;
    try {
      const res = await DocumentPicker.getDocumentAsync({ type: 'application/pdf', copyToCacheDirectory: true });
      if (res.canceled || !res.assets?.[0]) return;
      asset = res.assets[0];
    } catch { toast.show('Could not open the file picker.', 'error'); return; }
    const file = asset;
    if (typeof file.size === 'number' && file.size > 8 * 1024 * 1024) {
      setError({ message: 'That PDF is larger than 8 MB. Choose a smaller file or paste the text.', retry: pickPdf });
      return;
    }
    const upload = async (): Promise<ExtractResult> => {
      const form = new FormData();
      // @ts-ignore react-native FormData file
      form.append('file', { uri: file.uri, name: file.name || 'doc.pdf', type: 'application/pdf' });
      const token = await loadToken();
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), PDF_TIMEOUT_MS);
      let r: Response;
      try {
        r = await fetch(`${API}/extract-pdf`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form, signal: ctl.signal });
      } catch (e) {
        throw (e as Error)?.name === 'AbortError' ? Object.assign(new Error('timeout'), { code: 'timeout' }) : new ApiError(0, 'network', true);
      } finally { clearTimeout(timer); }
      if (!r.ok) {
        const detail = await r.json().then((j) => (typeof j?.detail === 'string' ? j.detail : '')).catch(() => '');
        throw new ApiError(r.status, detail);
      }
      return r.json();
    };
    const retry = () => { run(upload, true, retry); };
    retry();
  };

  const toggle = (it: ExtractItem) => {
    const { next, refused } = toggleWord(selected, it.headword);
    if (refused) toast.show(`You can learn up to ${SESSION_MAX} words in one session.`, 'info');
    setSelected(next);
    setFocus(it);
  };

  const learn = () => {
    const href = result ? sessionHref(selected, result.new) : null;
    if (!href) { toast.show('Select some words to learn.', 'error'); return; }
    router.push(href as Href);
  };

  const reset = () => { setResult(null); setSelected(new Set()); setError(null); setFocus(null); };   // the text stays

  const over = text.length > MAX_CHARS;

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <View style={styles.header}>
        <Pressable testID="import-back" onPress={() => router.back()} hitSlop={10} accessibilityRole="button" accessibilityLabel="Back">
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
        <AppText weight="semibold" size={20}>Learn From Anything</AppText>
        <View style={{ width: 28 }} />
      </View>

      {!result ? (
        <KeyboardAwareScrollView bottomOffset={20} contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
          <AppText size={15} color={colors.muted} style={{ lineHeight: 21 }}>
            Paste an article, notes or a page of a book, or upload a PDF with selectable text. We'll find the vocabulary worth learning. Nothing is saved until you start learning.
          </AppText>
          <TextInput
            testID="import-text-input"
            value={text}
            onChangeText={(v) => { setText(v); if (error) setError(null); }}
            placeholder="Paste your text here…"
            placeholderTextColor={colors.muted}
            multiline
            style={styles.textArea}
            textAlignVertical="top"
            accessibilityLabel="Text to learn from"
          />
          <AppText variant="caption" color={over ? colors.onErrorSoft : colors.muted} style={{ alignSelf: 'flex-end', marginTop: -8 }} testID="import-count">
            {`${text.length.toLocaleString('en')} / ${MAX_CHARS.toLocaleString('en')} characters`}
          </AppText>
          {error ? (
            <InlineNotice testID="import-error" message={error.message}
              action={{ label: 'Try again', onPress: error.retry, testID: 'import-retry' }} />
          ) : null}
          <Button label="Find words" icon="text-search" loading={loading} disabled={over} onPress={extractText} testID="extract-text-button" />
          <View style={styles.orRow}><View style={styles.line} /><AppText size={13} color={colors.muted}>or</AppText><View style={styles.line} /></View>
          <Button label="Upload a PDF" variant="ghost" icon="file-pdf-box" onPress={pickPdf} disabled={loading} testID="upload-pdf-button" />
          <AppText variant="caption" color={colors.muted} style={{ textAlign: 'center' }}>PDFs up to 8 MB; the first 20 pages are read. Scanned pages without text cannot be read.</AppText>
        </KeyboardAwareScrollView>
      ) : (
        <View style={{ flex: 1 }}>
          <ScrollView contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 96 }]} showsVerticalScrollIndicator={false}>
            <View style={styles.summary}>
              <Stat label="New" value={result.counts.new} color={colors.brand} styles={styles} />
              <Stat label="Learning" value={result.counts.learning} color={colors.warning} styles={styles} />
              <Stat label="Known" value={result.counts.known} color={colors.success} styles={styles} />
            </View>

            <AppText weight="medium" size={16} style={styles.section}>New words to learn</AppText>
            <AppText size={13} color={colors.muted} style={{ marginBottom: 12 }}>
              {`Tap to choose. Up to ${SESSION_MAX} words in one session; ${selected.size} chosen.`}
            </AppText>
            <View style={styles.chipWrap}>
              {result.new.map((it) => {
                const sel = selected.has(it.headword);
                return (
                  <Pressable key={it.headword} testID={`new-word-${it.headword}`} onPress={() => toggle(it)}
                    accessibilityRole="checkbox" accessibilityState={{ checked: sel }}
                    accessibilityLabel={`${itemLabel(it)}${it.in_bank ? '' : ', not in the Vocabist dictionary yet'}`}
                    style={[styles.wordChip, sel ? styles.chipSel : styles.chipUnsel, !it.in_bank && styles.chipOutside]}>
                    <Icon name={sel ? 'check-circle' : 'plus-circle-outline'} size={16} color={sel ? colors.onBrand : colors.muted} />
                    <AppText size={14} weight="medium" color={sel ? colors.onBrand : colors.onSurface}>{`${itemLabel(it)}${it.in_bank ? '' : ' *'}`}</AppText>
                  </Pressable>
                );
              })}
              {result.new.length === 0 ? <AppText size={14} color={colors.muted}>No new words found. You know them all!</AppText> : null}
            </View>
            {focus?.context ? (
              <View style={styles.context} testID="import-context">
                <AppText variant="caption" color={colors.muted}>{`“${itemLabel(focus)}” in your text`}</AppText>
                <AppText variant="body" style={{ marginTop: 2 }}>{focus.context}</AppText>
                {focus.simple_definition ? <AppText variant="caption" color={colors.onSurfaceTertiary} style={{ marginTop: 4 }}>{focus.simple_definition}</AppText> : null}
              </View>
            ) : null}
            {result.new.some((w) => !w.in_bank) ? (
              <AppText variant="caption" color={colors.muted} testID="import-outside-note">
                * Not in the Vocabist dictionary yet. Its meaning comes from a free dictionary (or is machine-written, and labelled so) when you start.
              </AppText>
            ) : null}
            {result.skipped_names?.length ? (
              <AppText variant="caption" color={colors.muted} testID="import-names">{`Left out as names: ${result.skipped_names.join(', ')}`}</AppText>
            ) : null}
            {result.truncated ? (
              <AppText variant="caption" color={colors.muted} testID="import-truncated">This is a long text: only the first words found are shown. Paste a shorter part to see more.</AppText>
            ) : null}

            {result.learning.length ? (
              <>
                <AppText weight="medium" size={16} style={styles.section}>Still learning</AppText>
                <View style={styles.chipWrap}>
                  {result.learning.map((it) => (
                    <Pressable key={it.headword} onPress={() => setFocus(it)} style={[styles.wordChip, styles.chipUnsel]} accessibilityRole="button">
                      <AppText size={14} weight="medium" color={colors.onSurfaceTertiary}>{itemLabel(it)}</AppText>
                    </Pressable>
                  ))}
                </View>
              </>
            ) : null}

            <Pressable onPress={reset} style={styles.resetRow} testID="import-reset" accessibilityRole="button">
              <Icon name="refresh" size={16} color={colors.brand} />
              <AppText size={14} weight="medium" color={colors.brand}>Edit the text or try another</AppText>
            </Pressable>
          </ScrollView>

          <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
            <Button label={`Learn ${selected.size} new word${selected.size === 1 ? '' : 's'}`} icon="school" onPress={learn} disabled={selected.size === 0} testID="learn-new-words-button" />
          </View>
        </View>
      )}

      {loading && result ? <View style={styles.loadingOverlay}><ActivityIndicator color={colors.brand} /></View> : null}
    </View>
  );
}

function Stat({ label, value, color, styles }: { label: string; value: number; color: string; styles: any }) {
  const { colors } = useTheme();
  return (
    <View style={styles.stat}>
      <AppText weight="semibold" size={24} color={color}>{value}</AppText>
      <AppText size={12} color={colors.muted}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: t.spacing.lg, paddingBottom: t.spacing.sm },
  scroll: { paddingHorizontal: t.spacing.lg, paddingTop: t.spacing.md, gap: t.spacing.lg },
  textArea: { minHeight: 200, maxHeight: 420, backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg, fontFamily: t.fontFamily.regular, fontSize: 16, color: t.colors.onSurface },
  orRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  line: { flex: 1, height: 1, backgroundColor: t.colors.divider },
  summary: { flexDirection: 'row', gap: t.spacing.md },
  stat: { flex: 1, alignItems: 'center', backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, paddingVertical: t.spacing.lg },
  section: { marginTop: t.spacing.xl },
  chipWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  wordChip: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: t.spacing.md, minHeight: 40, borderRadius: t.radius.pill, borderWidth: 1, maxWidth: '100%' },
  chipSel: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  chipUnsel: { backgroundColor: t.colors.surfaceSecondary, borderColor: t.colors.border },
  chipOutside: { borderStyle: 'dashed' },
  context: { padding: t.spacing.md, borderRadius: t.radius.md, borderLeftWidth: 3, borderLeftColor: t.colors.accent, backgroundColor: t.colors.surfaceSecondary },
  resetRow: { flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'center', marginTop: t.spacing.xxl, padding: t.spacing.sm, minHeight: 44 },
  footer: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: t.spacing.lg, paddingTop: t.spacing.md, backgroundColor: t.colors.surface, borderTopWidth: 1, borderTopColor: t.colors.divider },
  loadingOverlay: { ...({ position: 'absolute' } as any), top: 0, left: 0, right: 0, bottom: 0, backgroundColor: `${t.colors.surface}99`, alignItems: 'center', justifyContent: 'center' },
}));
