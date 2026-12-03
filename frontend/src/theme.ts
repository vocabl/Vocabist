import { useMemo } from 'react';
import { StyleSheet } from 'react-native';

// ============================================================================
// Vocabist theme — light mode only. Warm neutral surfaces, dark text and a
// single restrained accent (brand green). No gradients, glows or glass.
// ============================================================================

export const colors = {
  surface: '#FDFDFB',
  onSurface: '#1A1A18',
  surfaceSecondary: '#FFFFFF',
  onSurfaceSecondary: '#1A1A18',
  surfaceTertiary: '#F4F4F2',
  onSurfaceTertiary: '#3D3D3A',
  surfaceInverse: '#2B2B29',
  onSurfaceInverse: '#FFFFFF',

  brand: '#4A7C59',
  onBrand: '#FFFFFF',
  brandPrimary: '#4A7C59',
  onBrandPrimary: '#FFFFFF',
  brandSecondary: '#779C81',
  onBrandSecondary: '#132B1A',
  brandTertiary: '#E7F0E9',
  onBrandTertiary: '#294A34',

  success: '#3E7B51',
  onSuccess: '#FFFFFF',
  warning: '#D19036',
  onWarning: '#FFFFFF',
  error: '#B54D4D',
  onError: '#FFFFFF',
  info: '#4A7C59',
  onInfo: '#FFFFFF',

  border: '#EBEBE8',
  borderStrong: '#D6D6D2',
  divider: '#F0F0EE',
  muted: '#73736E',

  // Soft tints for icon tiles and quiet status backgrounds (never large fills).
  successSoft: '#E8F2EC',
  warningSoft: '#FBEEDD',
  onWarningSoft: '#7A4E12',
  errorSoft: '#FBEAEA',
  onErrorSoft: '#8A2F2F',
  neutralSoft: '#F4F4F2',
  /** Empty bar / track colour for progress indicators. */
  track: '#ECECE8',
} as const;

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
  xxxl: 48,
} as const;

export const radius = {
  sm: 6,
  md: 12,
  lg: 20,
  pill: 999,
} as const;

export const fontFamily = {
  regular: 'PlusJakartaSans-Regular',
  medium: 'PlusJakartaSans-Medium',
  semibold: 'PlusJakartaSans-SemiBold',
} as const;

export const fontSize = {
  sm: 12,
  base: 14,
  lg: 16,
  xl: 20,
  '2xl': 24,
  '3xl': 30,
  '4xl': 40,
} as const;

export const shadow = {
  sm: {
    shadowColor: '#1A1A18',
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.05,
    shadowRadius: 3,
    elevation: 1,
  },
  md: {
    shadowColor: '#1A1A18',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.07,
    shadowRadius: 12,
    elevation: 3,
  },
  lg: {
    shadowColor: '#1A1A18',
    shadowOffset: { width: 0, height: 8 },
    shadowOpacity: 0.1,
    shadowRadius: 24,
    elevation: 6,
  },
} as const;

/**
 * Type scale. Use these presets through <AppText variant="..."> instead of
 * picking sizes per screen, so every destination shares one hierarchy.
 */
export const typography = {
  display: { size: 30, lineHeight: 36, weight: 'semibold' },
  title: { size: 24, lineHeight: 30, weight: 'semibold' },
  heading: { size: 18, lineHeight: 24, weight: 'semibold' },
  bodyStrong: { size: 16, lineHeight: 22, weight: 'medium' },
  body: { size: 15, lineHeight: 22, weight: 'regular' },
  label: { size: 14, lineHeight: 20, weight: 'medium' },
  caption: { size: 13, lineHeight: 18, weight: 'regular' },
  overline: { size: 12, lineHeight: 16, weight: 'medium' },
} as const;

export type TypeVariant = keyof typeof typography;

export const layout = {
  /** Horizontal padding for every screen. */
  screenPadding: 20,
  /** Vertical gap between Home/Discover sections. */
  sectionGap: 28,
  /** Content is centred and capped on tablets / web. */
  maxContentWidth: 640,
  /** Minimum touch target (iOS HIG 44pt, Material 48dp). */
  minTouch: 44,
} as const;

export type Theme = {
  colors: typeof colors;
  spacing: typeof spacing;
  radius: typeof radius;
  fontFamily: typeof fontFamily;
  fontSize: typeof fontSize;
  shadow: typeof shadow;
  typography: typeof typography;
  layout: typeof layout;
};

const theme: Theme = { colors, spacing, radius, fontFamily, fontSize, shadow, typography, layout };

export function useTheme(): Theme {
  return theme;
}

// makeStyles: build a StyleSheet from a factory that receives the theme.
export function makeStyles<T extends StyleSheet.NamedStyles<T>>(
  factory: (t: Theme) => T | StyleSheet.NamedStyles<T>
): () => T {
  return function useStyles(): T {
    return useMemo(() => StyleSheet.create(factory(theme) as T), []);
  };
}
