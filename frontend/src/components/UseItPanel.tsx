import React, { useState } from 'react';
import { View, TextInput, ActivityIndicator, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { Button } from '@/src/components/Button';
import { api, ApiError } from '@/src/api/client';

type Feedback = {
  verified: { uses_word: boolean };
  ai: { meaning_fits: boolean; grammar_ok: boolean; feedback: string; suggestion: string | null } | null;
  ai_unavailable_reason?: string;
};

/**
 * Active use: the learner writes their own sentence. The server verifies that the
 * word (or an inflected form) is used; meaning/grammar feedback comes from an AI
 * model and is labelled as such. It never changes mastery or progress.
 */
export function UseItPanel({ wordId, headword }: { wordId: string; headword: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [text, setText] = useState('');
  const [loading, setLoading] = useState(false);
  const [fb, setFb] = useState<Feedback | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (text.trim().length < 3) return;
    setLoading(true);
    setError(null);
    setFb(null);
    try {
      setFb(await api<Feedback>(`/words/${wordId}/sentence-feedback`, { method: 'POST', body: { sentence: text.trim() }, timeoutMs: 40000 }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not check your sentence');
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={styles.box}>
      <AppText size={15} weight="medium">Write your own sentence with “{headword}”</AppText>
      <TextInput
        testID="use-it-input"
        value={text}
        onChangeText={(v) => { setText(v); if (fb) setFb(null); }}
        placeholder={`e.g. My teacher was ${headword} about…`}
        placeholderTextColor={colors.muted}
        multiline
        maxLength={400}
        style={styles.input}
        accessibilityLabel={`Your sentence using ${headword}`}
        returnKeyType="done"
        blurOnSubmit
        onSubmitEditing={submit}
      />
      <Button
        testID="use-it-submit"
        label={loading ? 'Checking…' : 'Check my sentence'}
        variant="secondary"
        size="md"
        disabled={loading || text.trim().length < 3}
        onPress={submit}
      />
      {loading ? <ActivityIndicator size="small" color={colors.brand} /> : null}
      {error ? <AppText size={14} color={colors.error}>{error}</AppText> : null}

      {fb ? (
        <View style={{ gap: 10 }}>
          <View style={styles.row}>
            <Icon name={fb.verified.uses_word ? 'check-circle' : 'close-circle'} size={18}
                  color={fb.verified.uses_word ? colors.success : colors.error} />
            <AppText size={14} style={{ flex: 1 }}>
              {fb.verified.uses_word ? `You used “${headword}”.` : `Your sentence doesn't use “${headword}” yet — try again.`}
            </AppText>
          </View>
          {fb.ai ? (
            <View style={styles.aiBox}>
              <AppText size={12} weight="medium" color={colors.onSurfaceTertiary} style={{ letterSpacing: 0.5 }}>
                AI FEEDBACK · A SUGGESTION, NOT A GRADE
              </AppText>
              <View style={styles.row}>
                <Pill ok={fb.ai.meaning_fits} label="Meaning" />
                <Pill ok={fb.ai.grammar_ok} label="Grammar" />
              </View>
              <AppText size={14} style={{ lineHeight: 21 }}>{fb.ai.feedback}</AppText>
              {fb.ai.suggestion ? (
                <AppText size={14} color={colors.onSurfaceTertiary} style={{ lineHeight: 21, fontStyle: 'italic' }}>
                  Try: {fb.ai.suggestion}
                </AppText>
              ) : null}
            </View>
          ) : fb.verified.uses_word && fb.ai_unavailable_reason ? (
            <AppText size={13} color={colors.muted}>{fb.ai_unavailable_reason}.</AppText>
          ) : null}
          <Pressable onPress={() => { setText(''); setFb(null); }} hitSlop={8} accessibilityRole="button" accessibilityLabel="Write another sentence">
            <AppText size={13} weight="medium" color={colors.brand}>Write another</AppText>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

function Pill({ ok, label }: { ok: boolean; label: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.pill, { backgroundColor: ok ? colors.brandTertiary : '#FBF0F0' }]}>
      <Icon name={ok ? 'check' : 'alert-outline'} size={13} color={ok ? colors.brand : colors.error} />
      <AppText size={12} weight="medium" color={ok ? colors.onBrandTertiary : colors.error}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  box: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.lg, gap: t.spacing.md },
  input: { minHeight: 72, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, padding: t.spacing.md, fontSize: 16, color: t.colors.onSurface, textAlignVertical: 'top', fontFamily: t.fontFamily.regular },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  aiBox: { backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.md, padding: t.spacing.md, gap: 8 },
  pill: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999 },
}));
