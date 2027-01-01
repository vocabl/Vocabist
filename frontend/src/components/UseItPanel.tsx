import React, { useRef, useState } from 'react';
import { View, TextInput, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { Button } from '@/src/components/Button';
import { api, ApiError } from '@/src/api/client';
import { feedbackSections, sourceLabel, tryAgainKeepsText, verdictLine, type StructuredFeedback } from '@/src/utils/learning';

type Feedback = {
  verified: { uses_word: boolean };
  ai: { meaning_fits: boolean; grammar_ok: boolean; feedback: string; suggestion: string | null } | null;
  ai_unavailable_reason?: string;
  /** Per-check results; "verified" ones are decided by the server, "ai" ones are model opinions. */
  categories?: { category: string; source: 'verified' | 'ai'; status: 'ok' | 'issue' | 'unknown'; message: string | null }[];
  /** Teacher-style parts; each says whether the server checked it or a model suggested it. */
  feedback?: StructuredFeedback;
};

/**
 * Active use: the learner writes their own sentence. The server verifies that the
 * word (or an inflected form) is used; meaning/grammar notes come from a language
 * model and are shown as guidance, not a grade. It never changes mastery or progress.
 */
export function UseItPanel({ wordId, headword }: { wordId: string; headword: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const inputRef = useRef<TextInput>(null);
  const [text, setText] = useState('');
  const [loading, setLoading] = useState(false);
  const [fb, setFb] = useState<Feedback | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [focused, setFocused] = useState(false);

  const submit = async () => {
    if (text.trim().length < 3 || loading) return;
    setLoading(true);
    setError(null);
    setFb(null);
    try {
      setFb(await api<Feedback>(`/words/${wordId}/sentence-feedback`, { method: 'POST', body: { sentence: text.trim() }, timeoutMs: 40000 }));
    } catch (e) {
      setError(
        e instanceof ApiError && e.network
          ? (e.code === 'timeout' ? 'The check took too long. Your sentence is still here; please try again.'
            : "You're offline. Your sentence is still here; try again when connected.")
          : "Couldn't check your sentence. Your sentence is still here; please try again.",
      );
    } finally {
      setLoading(false);
    }
  };

  const allGood = fb?.ai && fb.ai.meaning_fits && fb.ai.grammar_ok;
  // Server-checked issues other than the word itself (shown above): length, copied example, punctuation.
  const verifiedIssues = (fb?.categories ?? []).filter(
    (c) => c.source === 'verified' && c.category !== 'target_word' && c.status === 'issue' && c.message);

  return (
    <View style={{ gap: 12 }}>
      <TextInput
        ref={inputRef}
        testID="use-it-input"
        value={text}
        onChangeText={(v) => { setText(v); if (fb) setFb(null); if (error) setError(null); }}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        placeholder={`Write a sentence using “${headword}”`}
        placeholderTextColor={colors.muted}
        multiline
        maxLength={400}
        style={[styles.input, focused && styles.inputFocused]}
        accessibilityLabel={`Your sentence using ${headword}`}
        accessibilityHint="Write a sentence, then check it"
        maxFontSizeMultiplier={1.5}
      />
      <View style={styles.actionRow}>
        <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>{text.length}/400</AppText>
        <Button
          testID="use-it-submit"
          label="Check my sentence"
          size="md"
          loading={loading}
          disabled={text.trim().length < 3}
          onPress={submit}
        />
      </View>
      {error ? (
        <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite">{error}</AppText>
      ) : null}

      {fb?.feedback ? (
        <View style={styles.feedback} testID="use-it-feedback" accessibilityLiveRegion="polite">
          {fb.ai ? (
            <View style={styles.checks}>
              <Check ok={fb.ai.meaning_fits} label={fb.ai.meaning_fits ? 'Meaning fits' : 'Check the meaning'} />
              <Check ok={fb.ai.grammar_ok} label={fb.ai.grammar_ok ? 'Grammar looks right' : 'Check the grammar'} />
              <AppText variant="caption" color={colors.muted} style={{ alignSelf: 'center' }}>AI opinion</AppText>
            </View>
          ) : null}
          {verdictLine(fb.feedback) ? (
            <AppText variant="bodyStrong" testID="use-it-verdict" style={{ lineHeight: 22 }}>{verdictLine(fb.feedback)}</AppText>
          ) : null}
          {feedbackSections(fb.feedback).map((sec) => {
            const label = sourceLabel(sec.source);
            return (
              <View key={sec.key} testID={`use-it-${sec.key}`}
                    style={sec.key === 'natural_version' || sec.key === 'alternatives' ? styles.suggestion : undefined}>
                <AppText variant="overline" color={colors.onSurfaceTertiary}>{sec.title}</AppText>
                <AppText variant="body" style={{ marginTop: 4, lineHeight: 22 }}>
                  {sec.key === 'your_sentence' ? `“${sec.text}”` : sec.text}
                </AppText>
                {label ? <AppText variant="caption" color={colors.muted}>{label}</AppText> : null}
              </View>
            );
          })}
          {fb.ai ? (
            <AppText variant="caption" color={colors.muted} testID="use-it-ai-caveat">
              Parts marked as AI suggestions are automatic guidance. They can be wrong, so ask a teacher if you're unsure.
            </AppText>
          ) : null}
          {!fb.ai && fb.verified.uses_word && fb.ai_unavailable_reason ? (
            <AppText variant="caption" color={colors.muted}>
              {fb.ai_unavailable_reason}. The checks marked “Checked by Vocabist” are still accurate.
            </AppText>
          ) : null}
          <View style={styles.tryAgain}>
            <AppText variant="overline" color={colors.onSurfaceTertiary}>Try again</AppText>
            <AppText variant="body" style={{ lineHeight: 22 }}>{fb.feedback.try_again.prompt}</AppText>
            <Pressable
              testID="use-it-try-again"
              onPress={() => {
                if (!tryAgainKeepsText(fb.feedback)) setText('');
                setFb(null);
                inputRef.current?.focus();
              }}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Try again"
              style={styles.again}
            >
              <AppText variant="label" color={colors.brand}>
                {tryAgainKeepsText(fb.feedback) ? 'Edit my sentence' : 'Write another sentence'}
              </AppText>
            </Pressable>
          </View>
        </View>
      ) : fb ? (
        <View style={styles.feedback} testID="use-it-feedback" accessibilityLiveRegion="polite">
          <View style={styles.row}>
            <Icon name={fb.verified.uses_word ? 'check-circle' : 'alert-circle'} size={20}
                  color={fb.verified.uses_word ? colors.success : colors.warning} />
            <AppText variant="label" style={{ flex: 1 }}>
              {fb.verified.uses_word
                ? `You used “${headword}”.`
                : `Your sentence doesn't include “${headword}” yet. Try adding it.`}
            </AppText>
          </View>

          {verifiedIssues.map((c) => (
            <View key={c.category} style={styles.row} testID={`use-it-issue-${c.category}`}>
              <Icon name="alert-circle-outline" size={18} color={colors.warning} />
              <AppText variant="body" style={{ flex: 1 }}>{c.message}</AppText>
            </View>
          ))}

          {fb.ai ? (
            <>
              <View style={styles.checks}>
                <Check ok={fb.ai.meaning_fits} label={fb.ai.meaning_fits ? 'Meaning fits' : 'Check the meaning'} />
                <Check ok={fb.ai.grammar_ok} label={fb.ai.grammar_ok ? 'Grammar looks right' : 'Check the grammar'} />
              </View>
              <AppText variant="body" style={{ lineHeight: 22 }}>{fb.ai.feedback}</AppText>
              {fb.ai.suggestion && !allGood ? (
                <View style={styles.suggestion}>
                  <AppText variant="overline" color={colors.onSurfaceTertiary}>A more natural version</AppText>
                  <AppText variant="body" style={{ marginTop: 4, lineHeight: 22 }}>{fb.ai.suggestion}</AppText>
                </View>
              ) : null}
              <AppText variant="caption" color={colors.muted}>
                Automatic feedback to guide you. It can be wrong, so ask a teacher if you're unsure.
              </AppText>
            </>
          ) : fb.verified.uses_word && fb.ai_unavailable_reason ? (
            <AppText variant="caption" color={colors.muted}>
              {fb.ai_unavailable_reason}. The word check above is still accurate.
            </AppText>
          ) : null}

          <Pressable
            onPress={() => { setText(''); setFb(null); }}
            hitSlop={8}
            accessibilityRole="button"
            accessibilityLabel="Write another sentence"
            style={styles.again}
          >
            <AppText variant="label" color={colors.brand}>Write another sentence</AppText>
          </Pressable>
        </View>
      ) : null}
      <AppText variant="caption" color={colors.muted}>
        Writing sentences doesn't change your progress. Practise the word to build mastery.
      </AppText>
    </View>
  );
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.check, { backgroundColor: ok ? colors.successSoft : colors.warningSoft }]}>
      <Icon name={ok ? 'check' : 'alert-outline'} size={14} color={ok ? colors.success : colors.onWarningSoft} />
      <AppText variant="caption" weight="medium" color={ok ? colors.success : colors.onWarningSoft}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  input: {
    minHeight: 96, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, padding: t.spacing.md,
    fontSize: 16, lineHeight: 22, color: t.colors.onSurface, textAlignVertical: 'top', fontFamily: t.fontFamily.regular,
    backgroundColor: t.colors.surfaceSecondary,
  },
  inputFocused: { borderColor: t.colors.brand },
  actionRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  feedback: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg, gap: 10 },
  checks: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  check: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 5, borderRadius: t.radius.pill },
  suggestion: { backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.sm, padding: t.spacing.md },
  again: { minHeight: 36, justifyContent: 'center', alignSelf: 'flex-start' },
  tryAgain: { gap: 4, borderTopWidth: 1, borderTopColor: t.colors.border, paddingTop: t.spacing.md },
}));
