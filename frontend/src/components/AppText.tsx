import React from 'react';
import { Text, TextProps } from 'react-native';
import { colors, fontFamily, fontSize, typography, type TypeVariant } from '@/src/theme';

type Weight = 'regular' | 'medium' | 'semibold';

type Props = TextProps & {
  /** Preset from the shared type scale; explicit size/weight override it. */
  variant?: TypeVariant;
  size?: number;
  weight?: Weight;
  color?: string;
  children?: React.ReactNode;
};

const familyFor: Record<Weight, string> = {
  regular: fontFamily.regular,
  medium: fontFamily.medium,
  semibold: fontFamily.semibold,
};

export function AppText({ variant, size, weight, color, style, children, ...rest }: Props) {
  const preset = variant ? typography[variant] : undefined;
  const w: Weight = weight ?? (preset?.weight as Weight | undefined) ?? 'regular';
  const s = size ?? preset?.size ?? fontSize.base;
  // Keep the preset line height only when the size was not overridden.
  const lineHeight = preset && size === undefined ? preset.lineHeight : undefined;
  return (
    <Text
      maxFontSizeMultiplier={1.6}
      {...rest}
      style={[
        { fontFamily: familyFor[w], fontSize: s, color: color ?? colors.onSurface },
        lineHeight ? { lineHeight } : null,
        style,
      ]}
    >
      {children}
    </Text>
  );
}
