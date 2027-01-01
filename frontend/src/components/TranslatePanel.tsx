import React, { useEffect, useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { api, ApiError } from '@/src/api/client';
import { storage } from '@/src/utils/storage';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { panelLanguage } from '@/src/utils/translateLanguage';
import { ScrollView } from '@/src/components/Scrollable';

// Languages verified end-to-end through the backend translation route.
export const LANGUAGES: { code: string; label: string; native: string }[] = [
  { code: 'hi', label: 'Hindi', native: 'हिन्दी' },
  { code: 'es', label: 'Spanish', native: 'Español' },
  { code: 'fr', label: 'French', native: 'Français' },
  { code: 'de', label: 'German', native: 'Deutsch' },
  { code: 'ja', label: 'Japanese', native: '日本語' },
  { code: 'zh', label: 'Chinese', native: '中文' },
  { code: 'pt', label: 'Portuguese', native: 'Português' },
  { code: 'ar', label: 'Arabic', native: 'العربية' },
];
/** Device-only key from before Phase 7.2. Read once as a fallback; no longer written. */
const LEGACY_KEY = 'vocabist.translationLanguage';

type Result = { definition?: string; example?: string };

// Session-level translation cache: the same text+language is fetched once and shared by every
// mounted panel (word pages, re-opens), so repeated taps and navigating away and back do not
// re-request. Failed/cancelled requests are removed so Retry really retries.
const translationCache = new Map<string, string>();
const translationInFlight = new Map<string, Promise<string>>();
const cacheId = (code: string, text: string) => `${code}|${text}`;

export function __translationCacheSize(): number {
  return translationCache.size;
}

export function __clearTranslationCache(): void {
  translationCache.clear();
  translationInFlight.clear();
}

/**
 * "In your language": translates the English meaning (and one example) on
 * request. Visually secondary to the definition and labelled as a machine
 * translation. The language is the account's "Explain meanings in" preference (saved on the
 * server); choosing one here changes that same preference.
 */
export function TranslatePanel({ definition, example }: { definition?: string; example?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const { prefs, update } = usePreferences();
  const [legacy, setLegacy] = useState<string | null>(null);
  // the language picked on this page (shown even if saving the preference fails)
  const [chosen, setChosen] = useState<string | null>(null);
  const lang = chosen ?? panelLanguage(prefs.explanation_language, legacy, LANGUAGES.map((l) => l.code));
  const [picking, setPicking] = useState(false);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reqSeqRef = React.useRef(0);
  const abortRef = React.useRef<AbortController | null>(null);

  useEffect(() => {
    storage.getItem(LEGACY_KEY).then((v) => setLegacy(v)).catch(() => {});
    return () => { abortRef.current?.abort(); };
  }, []);

  const cancel = () => {
    reqSeqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
  };

  const run = async (code: string) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const seq = ++reqSeqRef.current;
    setChosen(code);
    setPicking(false);
    // the same account preference as Preferences -> "Explain meanings in"
    if (code !== prefs.explanation_language) update({ explanation_language: code }).catch(() => {});
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const call = (text: string): Promise<string> => {
        const id = cacheId(code, text);
        const hit = translationCache.get(id);
        if (hit) return Promise.resolve(hit);
        const running = translationInFlight.get(id);
        if (running) return running;
        const p = api<{ translation: string }>('/translate', {
          method: 'POST',
          body: { text, target_language: code, source_language: 'en' },
          signal: ctrl.signal,
        }).then((r) => {
          translationCache.set(id, r.translation);
          return r.translation;
        }).finally(() => {
          translationInFlight.delete(id);
        });
        translationInFlight.set(id, p);
        return p;
      };
      const [defRes, exRes] = await Promise.allSettled([
        definition ? call(definition) : Promise.resolve(undefined),
        example ? call(example) : Promise.resolve(undefined),
      ]);
      if (seq !== reqSeqRef.current || ctrl.signal.aborted) return;
      const def = defRes.status === 'fulfilled' ? defRes.value : undefined;
      const ex = exRes.status === 'fulfilled' ? exRes.value : undefined;
      if (!def && !ex) {
        const firstErr = defRes.status === 'rejected' ? defRes.reason : exRes.status === 'rejected' ? exRes.reason : new Error('empty');
        throw firstErr;
      }
      setResult({ definition: def, example: ex });
    } catch (e) {
      if (seq !== reqSeqRef.current || ctrl.signal.aborted) return;
      setError(
        e instanceof ApiError && e.network
          ? "You're offline. Connect to see the translation."
          : 'Translation is unavailable right now.',
      );
    } finally {
      if (seq === reqSeqRef.current) setLoading(false);
    }
  };

  const current = LANGUAGES.find((l) => l.code === lang);

  const picker = (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.langs} style={styles.langRail}>
      {LANGUAGES.map((l) => (
        <Pressable
          key={l.code}
          testID={`translate-lang-${l.code}`}
          onPress={() => run(l.code)}
          style={({ pressed }) => [styles.lang, l.code === lang && styles.langActive, pressed && { opacity: 0.8 }]}
          accessibilityRole="button"
          accessibilityState={{ selected: l.code === lang }}
          accessibilityLabel={`Translate to ${l.label}`}
        >
          <AppText variant="label">{l.native}</AppText>
          <AppText size={11} color={colors.muted}>{l.label}</AppText>
        </Pressable>
      ))}
    </ScrollView>
  );

  return (
    <View style={styles.box} testID="translate-panel">
      {picking ? (
        <>
          <AppText variant="caption" color={colors.muted}>Choose your language</AppText>
          {picker}
        </>
      ) : loading ? (
        <View style={styles.row} accessibilityLiveRegion="polite">
          <ActivityIndicator size="small" color={colors.brand} />
          <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>Translating into {current?.label ?? 'your language'}…</AppText>
          <Pressable onPress={cancel} hitSlop={8} accessibilityRole="button" accessibilityLabel="Cancel translation" style={styles.textBtn} testID="translate-cancel">
            <AppText variant="caption" color={colors.brand}>Cancel</AppText>
          </Pressable>
        </View>
      ) : result && current ? (
        <View style={{ gap: 8 }} testID="translate-result">
          <View style={styles.resultHead}>
            <AppText variant="overline" color={colors.onSurfaceTertiary}>{current.label} · machine translation</AppText>
            <Pressable onPress={() => setPicking(true)} hitSlop={10} accessibilityRole="button" accessibilityLabel="Change language" style={styles.textBtn}>
              <AppText variant="caption" color={colors.brand}>Change</AppText>
            </Pressable>
          </View>
          {result.definition ? <AppText variant="bodyStrong" style={{ lineHeight: 24 }}>{result.definition}</AppText> : null}
          {result.example ? (
            <AppText variant="body" color={colors.onSurfaceTertiary} style={{ lineHeight: 22 }}>{result.example}</AppText>
          ) : null}
        </View>
      ) : (
        <View style={styles.row}>
          <Icon name="translate" size={20} color={colors.onSurfaceTertiary} />
          <Pressable
            testID="translate-open"
            style={{ flex: 1, minHeight: 44, justifyContent: 'center' }}
            onPress={() => (current ? run(current.code) : setPicking(true))}
            accessibilityRole="button"
            accessibilityLabel={current ? `Show the meaning in ${current.label}` : 'Choose a language to translate into'}
          >
            <AppText variant="label">{current ? `Show in ${current.label}` : 'Choose your language'}</AppText>
            <AppText variant="caption" color={colors.muted}>The meaning and an example</AppText>
          </Pressable>
          {current ? (
            <Pressable onPress={() => setPicking(true)} hitSlop={10} accessibilityRole="button" accessibilityLabel="Change language" style={styles.textBtn}>
              <AppText variant="caption" color={colors.brand}>Change</AppText>
            </Pressable>
          ) : (
            <Icon name="chevron-right" size={20} color={colors.muted} />
          )}
        </View>
      )}
      {error && !loading && !picking ? (
        <View style={[styles.row, { marginTop: 8 }]} accessibilityLiveRegion="polite">
          <Icon name="alert-circle-outline" size={18} color={colors.onErrorSoft} />
          <AppText variant="caption" color={colors.onErrorSoft} style={{ flex: 1 }}>{error}</AppText>
          {lang ? (
            <Pressable onPress={() => run(lang)} hitSlop={8} accessibilityRole="button" accessibilityLabel="Retry translation" style={styles.textBtn}>
              <AppText variant="caption" color={colors.brand}>Retry</AppText>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  box: { backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.md, padding: t.spacing.lg },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  langRail: { marginTop: t.spacing.sm, marginHorizontal: -t.spacing.lg },
  langs: { gap: t.spacing.sm, paddingHorizontal: t.spacing.lg },
  lang: {
    paddingHorizontal: t.spacing.md, paddingVertical: 8, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary, alignItems: 'center', minWidth: 80, minHeight: 48, justifyContent: 'center',
  },
  langActive: { borderColor: t.colors.brand, backgroundColor: t.colors.brandTertiary },
  resultHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  textBtn: { minHeight: 32, justifyContent: 'center', paddingLeft: t.spacing.sm },
}));
