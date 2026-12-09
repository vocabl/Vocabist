import React from 'react';
import { Text, TextProps } from 'react-native';
import { fontFamily, fontSize, typography, useTheme, type TypeVariant } from '@/src/theme';

type Weight = 'regular' | 'medium' | 'semibold';
export type Family = 'sans' | 'serif';

type Props = TextProps & {
  /** Preset from the shared type scale (src/theme.ts typography); explicit props override it. */
  variant?: TypeVariant;
  size?: number;
  weight?: Weight;
  /** 'serif' = Cormorant Garamond (wordmark, editorial headings); default from the preset, else sans. */
  family?: Family;
  color?: string;
  children?: React.ReactNode;
};

/** The font file for a family and weight (Cormorant ships Regular and SemiBold only). */
export function fontFor(family: Family, weight: Weight): string {
  if (family === 'serif') return weight === 'regular' ? fontFamily.serif : fontFamily.serifSemibold;
  return weight === 'medium' ? fontFamily.medium : weight === 'semibold' ? fontFamily.semibold : fontFamily.regular;
}

export function AppText({ variant, size, weight, family, color, style, children, ...rest }: Props) {
  const { colors } = useTheme();
  const preset = variant ? typography[variant] : undefined;
  const w: Weight = weight ?? (preset?.weight as Weight | undefined) ?? 'regular';
  const f: Family = family ?? (preset?.family as Family | undefined) ?? 'sans';
  const s = size ?? preset?.size ?? fontSize.base;
  // Keep the preset line height only when the size was not overridden.
  const lineHeight = preset && size === undefined ? preset.lineHeight : undefined;
  return (
    <Text
      maxFontSizeMultiplier={1.6}
      {...rest}
      style={[
        { fontFamily: fontFor(f, w), fontSize: s, color: color ?? colors.onSurface },
        lineHeight ? { lineHeight } : null,
        style,
      ]}
    >
      {children}
    </Text>
  );
}
