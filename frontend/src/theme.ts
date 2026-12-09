import { useMemo } from 'react';
import { StyleSheet } from 'react-native';

// ============================================================================
// Vocabist theme — light mode only. Brand: midnight navy, warm ivory, muted gold, with
// pale blue-grey tints. Green is used only for "correct / success" states, never as brand.
// No other hues, gradients, glows or glass.
// ============================================================================

export const palette = {
  navy: '#0B2545',
  gold: '#D08A2B',
  ivory: '#F8F4EA',
  blueGrey: '#E2E8F0',
  navySoft: '#44546D',
  navyMist: '#8792A5',
} as const;

export const colors = {
  surface: palette.ivory,
  onSurface: '#14213A',
  surfaceSecondary: '#FFFDF8',
  onSurfaceSecondary: '#14213A',
  surfaceTertiary: '#EFEADF',
  onSurfaceTertiary: '#2E3B52',
  surfaceInverse: palette.navy,
  onSurfaceInverse: palette.ivory,

  brand: palette.navy,
  onBrand: '#FFFFFF',
  brandPrimary: palette.navy,
  onBrandPrimary: '#FFFFFF',
  brandSecondary: palette.navyMist,
  onBrandSecondary: palette.navy,
  brandTertiary: palette.blueGrey,
  onBrandTertiary: palette.navy,
  /** Muted gold: small accents (rules, highlights, streak), never body text on ivory. */
  accent: palette.gold,
  onAccent: palette.navy,

  success: '#3E7B51',
  onSuccess: '#FFFFFF',
  warning: palette.gold,
  onWarning: palette.navy,
  error: '#B54D4D',
  onError: '#FFFFFF',
  info: palette.navy,
  onInfo: '#FFFFFF',

  border: '#E5DFD1',
  borderStrong: '#CFC8B6',
  divider: '#EEE8DB',
  muted: '#566175',

  // Soft tints for icon tiles and quiet status backgrounds (never large fills).
  successSoft: '#E6EFE8',
  warningSoft: '#F6E8D3',
  onWarningSoft: '#6E4710',
  errorSoft: '#F8E7E4',
  onErrorSoft: '#8A2F2F',
  neutralSoft: '#EFEADF',
  /** Empty bar / track colour for progress indicators. */
  track: '#E6E0D3',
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

/**
 * Two families, bundled (assets/fonts, SIL OFL 1.1) and loaded before the first screen is shown
 * (app/_layout.tsx), so there is no font flash:
 *   DM Sans             every interface and learning text (regular / medium / semibold)
 *   Cormorant Garamond  the wordmark and editorial headings only (serif / serifSemibold),
 *                       through the 'brand', 'display' and 'editorial' type presets
 */
export const fontFamily = {
  regular: 'DMSans-Regular',
  medium: 'DMSans-Medium',
  semibold: 'DMSans-SemiBold',
  serif: 'CormorantGaramond-Regular',
  serifSemibold: 'CormorantGaramond-SemiBold',
} as const;

/** Files for useFonts (app/_layout.tsx); the only place font files are referenced. */
export const FONT_FILES = {
  'DMSans-Regular': require('../assets/fonts/DMSans-Regular.ttf'),
  'DMSans-Medium': require('../assets/fonts/DMSans-Medium.ttf'),
  'DMSans-SemiBold': require('../assets/fonts/DMSans-SemiBold.ttf'),
  'CormorantGaramond-Regular': require('../assets/fonts/CormorantGaramond-Regular.ttf'),
  'CormorantGaramond-SemiBold': require('../assets/fonts/CormorantGaramond-SemiBold.ttf'),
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
/**
 * The type scale. `family: 'serif'` presets use Cormorant Garamond, which runs small: its sizes
 * are set about 20 % larger than a sans heading of the same rank. Use serif presets for the
 * wordmark, page titles and editorial headings; keep learning content (definitions, examples,
 * questions, answers, settings) in the sans presets.
 */
export const typography = {
  brand: { size: 34, lineHeight: 40, weight: 'semibold', family: 'serif' },
  display: { size: 32, lineHeight: 38, weight: 'semibold', family: 'serif' },
  editorial: { size: 24, lineHeight: 30, weight: 'semibold', family: 'serif' },
  title: { size: 24, lineHeight: 30, weight: 'semibold', family: 'sans' },
  heading: { size: 18, lineHeight: 24, weight: 'semibold', family: 'sans' },
  bodyStrong: { size: 16, lineHeight: 22, weight: 'medium', family: 'sans' },
  body: { size: 15, lineHeight: 22, weight: 'regular', family: 'sans' },
  label: { size: 14, lineHeight: 20, weight: 'medium', family: 'sans' },
  caption: { size: 13, lineHeight: 18, weight: 'regular', family: 'sans' },
  overline: { size: 12, lineHeight: 16, weight: 'medium', family: 'sans' },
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
