import React from 'react';
import { View, Pressable, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme, type Theme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';

export type Tone = 'brand' | 'accent' | 'warning' | 'error' | 'success' | 'neutral';

export function toneColors(colors: Theme['colors'], tone: Tone) {
  switch (tone) {
    case 'accent': return { bg: colors.warningSoft, fg: colors.accent };
    case 'warning': return { bg: colors.warningSoft, fg: colors.warning };
    case 'error': return { bg: colors.errorSoft, fg: colors.error };
    case 'success': return { bg: colors.successSoft, fg: colors.success };
    case 'neutral': return { bg: colors.neutralSoft, fg: colors.onSurfaceTertiary };
    default: return { bg: colors.brandTertiary, fg: colors.brand };
  }
}

type IconName = React.ComponentProps<typeof Icon>['name'];

/** Small rounded square holding an icon, tinted by tone. */
export function IconTile({ name, tone = 'brand', size = 44 }: { name: IconName; tone?: Tone; size?: number }) {
  const { colors, radius } = useTheme();
  const c = toneColors(colors, tone);
  return (
    <View style={{ width: size, height: size, borderRadius: radius.md, backgroundColor: c.bg, alignItems: 'center', justifyContent: 'center' }}>
      <Icon name={name} size={Math.round(size * 0.5)} color={c.fg} />
    </View>
  );
}

type Props = {
  title: string;
  subtitle?: string;
  /** Small text above the title, e.g. "Continue learning". */
  eyebrow?: string;
  icon?: IconName;
  tone?: Tone;
  /** Custom trailing content; defaults to a chevron when the row is pressable. */
  trailing?: React.ReactNode;
  onPress?: () => void;
  /** 'card' = bordered surface; 'open' = unboxed hairline row; 'plain' = bare row inside a surface. */
  variant?: 'card' | 'open' | 'plain';
  style?: StyleProp<ViewStyle>;
  testID?: string;
  accessibilityLabel?: string;
  accessibilityHint?: string;
};

/** One learning activity or destination: icon, title, supporting line, action. */
export function ListRow({
  title, subtitle, eyebrow, icon, tone = 'brand', trailing, onPress, variant = 'open', style, testID,
  accessibilityLabel, accessibilityHint,
}: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const body = (
    <>
      {icon ? <IconTile name={icon} tone={tone} /> : null}
      <View style={{ flex: 1, minWidth: 0 }}>
        {eyebrow ? <AppText variant="overline" color={colors.muted} style={{ marginBottom: 2 }}>{eyebrow}</AppText> : null}
        <AppText variant="bodyStrong" numberOfLines={2}>{title}</AppText>
        {subtitle ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }} numberOfLines={2}>{subtitle}</AppText> : null}
      </View>
      {trailing ?? (onPress ? <Icon name="chevron-right" size={22} color={colors.muted} /> : null)}
    </>
  );
  const base = [styles.row, variant === 'card' && styles.card, variant === 'open' && styles.open, style];
  if (!onPress) return <View testID={testID} style={base}>{body}</View>;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? [eyebrow, title, subtitle].filter(Boolean).join(', ')}
      accessibilityHint={accessibilityHint}
      style={({ pressed }) => [...base, pressed && styles.pressed]}
    >
      {body}
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, minHeight: 60 },
  open: {
    paddingVertical: t.spacing.md,
    paddingHorizontal: 2,
    borderBottomWidth: 1,
    borderBottomColor: t.colors.divider,
  },
  card: {
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    paddingHorizontal: t.spacing.lg,
    paddingVertical: t.spacing.md,
  },
  pressed: { backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.md, transform: [{ scale: 0.99 }] },
}));
