import React, { useEffect, useState } from 'react';
import { View, Pressable, ActivityIndicator, ScrollView } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { api, ApiError } from '@/src/api/client';
import { storage } from '@/src/utils/storage';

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
const PREF_KEY = 'vocabist.translationLanguage';

type Result = { definition?: string; example?: string };

export function TranslatePanel({ definition, example }: { definition?: string; example?: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [lang, setLang] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    storage.getItem(PREF_KEY).then((v) => setLang(v)).catch(() => {});
  }, []);

  const run = async (code: string) => {
    setLang(code);
    setPicking(false);
    setLoading(true);
    setError(null);
    setResult(null);
    storage.setItem(PREF_KEY, code).catch(() => {});
    try {
      const call = (text: string) =>
        api<{ translation: string }>('/translate', {
          method: 'POST',
          body: { text, target_language: code, source_language: 'en' },
        }).then((r) => r.translation);
      const [def, ex] = await Promise.all([
        definition ? call(definition) : Promise.resolve(undefined),
        example ? call(example) : Promise.resolve(undefined),
      ]);
      setResult({ definition: def, example: ex });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Translation is unavailable right now');
    } finally {
      setLoading(false);
    }
  };

  const current = LANGUAGES.find((l) => l.code === lang);

  return (
    <View style={styles.box}>
      {!result && !loading && !picking ? (
        <Pressable
          testID="translate-open"
          style={styles.row}
          onPress={() => (current ? run(current.code) : setPicking(true))}
          accessibilityRole="button"
          accessibilityLabel={current ? `Translate to ${current.label}` : 'Choose a language to translate into'}
        >
          <Icon name="translate" size={20} color={colors.brand} />
          <View style={{ flex: 1 }}>
            <AppText size={15} weight="medium">{current ? `Show in ${current.label}` : 'Translate'}</AppText>
            <AppText size={13} color={colors.muted}>Meaning and example in your language</AppText>
          </View>
          {current ? (
            <Pressable onPress={() => setPicking(true)} hitSlop={10} accessibilityRole="button" accessibilityLabel="Change language">
              <AppText size={13} weight="medium" color={colors.brandSecondary}>Change</AppText>
            </Pressable>
          ) : (
            <Icon name="chevron-right" size={20} color={colors.muted} />
          )}
        </Pressable>
      ) : null}

      {picking ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.langs}>
          {LANGUAGES.map((l) => (
            <Pressable
              key={l.code}
              testID={`translate-lang-${l.code}`}
              onPress={() => run(l.code)}
              style={[styles.lang, l.code === lang && styles.langActive]}
              accessibilityRole="button"
              accessibilityLabel={`Translate to ${l.label}`}
            >
              <AppText size={14} weight="medium">{l.native}</AppText>
              <AppText size={11} color={colors.muted}>{l.label}</AppText>
            </Pressable>
          ))}
        </ScrollView>
      ) : null}

      {loading ? (
        <View style={styles.row}>
          <ActivityIndicator size="small" color={colors.brand} />
          <AppText size={14} color={colors.muted}>Translating…</AppText>
        </View>
      ) : null}

      {error ? (
        <View style={styles.row}>
          <Icon name="alert-circle-outline" size={18} color={colors.error} />
          <AppText size={14} color={colors.onSurfaceTertiary} style={{ flex: 1 }}>{error}</AppText>
          {lang ? (
            <Pressable onPress={() => run(lang)} hitSlop={8} accessibilityRole="button" accessibilityLabel="Retry translation">
              <AppText size={13} weight="medium" color={colors.brand}>Retry</AppText>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {result && current ? (
        <View style={{ gap: 10 }}>
          <View style={styles.resultHead}>
            <AppText size={12} weight="medium" color={colors.onSurfaceTertiary} style={{ letterSpacing: 0.5 }}>
              {current.label.toUpperCase()} · MACHINE TRANSLATION
            </AppText>
            <Pressable onPress={() => setPicking(true)} hitSlop={8} accessibilityRole="button" accessibilityLabel="Change language">
              <AppText size={13} weight="medium" color={colors.brandSecondary}>Change</AppText>
            </Pressable>
          </View>
          {result.definition ? <AppText size={16} style={{ lineHeight: 24 }}>{result.definition}</AppText> : null}
          {result.example ? (
            <AppText size={15} color={colors.onSurfaceTertiary} style={{ lineHeight: 22, fontStyle: 'italic' }}>
              {result.example}
            </AppText>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  box: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.lg, gap: t.spacing.md },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  langs: { gap: t.spacing.sm },
  lang: { paddingHorizontal: t.spacing.md, paddingVertical: 8, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, alignItems: 'center', minWidth: 76 },
  langActive: { borderColor: t.colors.brand, backgroundColor: t.colors.brandTertiary },
  resultHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
}));
