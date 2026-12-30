import React, { createContext, useContext, useMemo } from 'react';
import { StyleSheet } from 'react-native';

// ============================================================================
// Vocabist Playful Precision design system: crisp daylight cool-slate canvas and
// deep midnight obsidian-slate dark mode, Electric Cobalt brand action, Coral
// Flame energetic accent, and Outfit Display + DM Sans body typography.
// Every colour on screen comes from these tokens via useTheme() / makeStyles().
// ============================================================================

export const palette = {
  cobalt: '#2246D2',
  cobaltDeep: '#18339E',
  coral: '#C4430B',
  coralBright: '#FF6B2C',
  canvas: '#F4F7FC',
  iceTint: '#E3EBFF',
  slateSoft: '#3F4E66',
  slateMist: '#6B7C99',
} as const;

export const colors = {
  surface: palette.canvas,
  onSurface: '#0F172A',
  surfaceSecondary: '#FFFFFF',
  onSurfaceSecondary: '#1E293B',
  surfaceTertiary: '#E8EEF9',
  onSurfaceTertiary: '#3F4E66',
  surfaceInverse: '#0F172A',
  onSurfaceInverse: '#F4F7FC',

  brand: palette.cobalt,
  onBrand: '#FFFFFF',
  brandPrimary: palette.cobalt,
  onBrandPrimary: '#FFFFFF',
  brandSecondary: '#D5E0FC',
  onBrandSecondary: '#163194',
  brandTertiary: palette.iceTint,
  onBrandTertiary: '#1935A6',
  /** Energetic coral flame accent for streaks, mastery cues, and badges. */
  accent: palette.coral,
  onAccent: '#FFFFFF',

  success: '#087A52',
  onSuccess: '#FFFFFF',
  warning: '#B84D00',
  onWarning: '#FFFFFF',
  error: '#CE223D',
  onError: '#FFFFFF',
  info: '#0969A8',
  onInfo: '#FFFFFF',

  border: '#DCE4F2',
  borderStrong: '#BCC9E0',
  divider: '#E6ECF7',
  muted: '#4F5E76',

  // Tints for icon wells, callouts, and interactive states.
  successSoft: '#E2F7EE',
  warningSoft: '#FFF0E3',
  onWarningSoft: '#853400',
  errorSoft: '#FFE6EB',
  onErrorSoft: '#8D1429',
  neutralSoft: '#E8EEF9',
  /** Empty bar / track colour for progress indicators. */
  track: '#DDE5F4',
} as const;

export type ColorTokens = { [K in keyof typeof colors]: string };

/**
 * Dark scheme: deep midnight obsidian-slate (never pure black), crisp alabaster ink,
 * luminous cobalt primary, and bright coral accent. Every text pair >= 4.5:1 WCAG AA.
 */
export const darkColors: ColorTokens = {
  surface: '#0B1120',
  onSurface: '#F3F6FD',
  surfaceSecondary: '#131C31',
  onSurfaceSecondary: '#E3EAF7',
  surfaceTertiary: '#1B2642',
  onSurfaceTertiary: '#BAC6DD',
  surfaceInverse: '#F4F7FC',
  onSurfaceInverse: '#0F172A',

  brand: '#769BFF',
  onBrand: '#071029',
  brandPrimary: '#5882FF',
  onBrandPrimary: '#060D21',
  brandSecondary: '#273A6B',
  onBrandSecondary: '#D8E3FF',
  brandTertiary: '#1C2B54',
  onBrandTertiary: '#C9D8FF',
  accent: '#FF8747',
  onAccent: '#1A0B02',

  success: '#34D399',
  onSuccess: '#05261A',
  warning: '#FFB14D',
  onWarning: '#211202',
  error: '#FF6B81',
  onError: '#29060C',
  info: '#58C9F3',
  onInfo: '#05202E',

  border: '#253354',
  borderStrong: '#384B78',
  divider: '#1D2945',
  muted: '#96A5C2',

  successSoft: '#103227',
  warningSoft: '#362210',
  onWarningSoft: '#FFD59B',
  errorSoft: '#391620',
  onErrorSoft: '#FFC2CB',
  neutralSoft: '#1B2642',
  track: '#22304F',
};

export const cefrTones = {
  light: {
    A: { bg: '#DFF5F7', ink: '#0A5E6D', accent: '#0D94A6' },
    B: { bg: '#E3EBFF', ink: '#1935A6', accent: '#2246D2' },
    C: { bg: '#FFEBE0', ink: '#943404', accent: '#FF6B2C' },
  },
  dark: {
    A: { bg: '#11333B', ink: '#84E6F2', accent: '#38CBE0' },
    B: { bg: '#1C2B54', ink: '#C9D8FF', accent: '#769BFF' },
    C: { bg: '#3A2112', ink: '#FFC2A1', accent: '#FF8747' },
  },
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
  sm: 8,
  md: 14,
  lg: 20,
  pill: 999,
} as const;

/**
 * Two families, bundled (assets/fonts, SIL OFL 1.1) and loaded before the first screen is shown
 * (app/_layout.tsx), so there is no font flash:
 *   DM Sans   every interface, control and learning body text (regular / medium / semibold)
 *   Outfit    expressive geometric display headings and hero wordmarks (display / displayBold)
 */
export const fontFamily = {
  regular: 'DMSans-Regular',
  medium: 'DMSans-Medium',
  semibold: 'DMSans-SemiBold',
  display: 'Outfit-SemiBold',
  displayBold: 'Outfit-Bold',
} as const;

/** Files for useFonts (app/_layout.tsx); the only place font files are referenced. */
export const FONT_FILES = {
  'DMSans-Regular': require('../assets/fonts/DMSans-Regular.ttf'),
  'DMSans-Medium': require('../assets/fonts/DMSans-Medium.ttf'),
  'DMSans-SemiBold': require('../assets/fonts/DMSans-SemiBold.ttf'),
  'Outfit-SemiBold': require('../assets/fonts/Outfit-SemiBold.ttf'),
  'Outfit-Bold': require('../assets/fonts/Outfit-Bold.ttf'),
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
    shadowColor: '#0F172A',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.05,
    shadowRadius: 6,
    elevation: 1,
  },
  md: {
    shadowColor: '#0F172A',
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.08,
    shadowRadius: 16,
    elevation: 3,
  },
  lg: {
    shadowColor: '#0F172A',
    shadowOffset: { width: 0, height: 12 },
    shadowOpacity: 0.12,
    shadowRadius: 28,
    elevation: 6,
  },
} as const;

/**
 * Type scale. Use these presets through <AppText variant="..."> instead of
 * picking sizes per screen, so every destination shares one hierarchy.
 * Display and heading presets use Outfit geometric display typography; body,
 * labels, definitions and controls use DM Sans.
 */
export const typography = {
  brand: { size: 32, lineHeight: 38, weight: 'bold', family: 'display' },
  display: { size: 30, lineHeight: 36, weight: 'bold', family: 'display' },
  editorial: { size: 24, lineHeight: 30, weight: 'semibold', family: 'display' },
  title: { size: 22, lineHeight: 28, weight: 'semibold', family: 'display' },
  heading: { size: 18, lineHeight: 24, weight: 'semibold', family: 'display' },
  bodyStrong: { size: 16, lineHeight: 22, weight: 'semibold', family: 'sans' },
  body: { size: 15, lineHeight: 22, weight: 'regular', family: 'sans' },
  label: { size: 14, lineHeight: 20, weight: 'semibold', family: 'sans' },
  caption: { size: 13, lineHeight: 18, weight: 'regular', family: 'sans' },
  overline: { size: 11, lineHeight: 15, weight: 'semibold', family: 'sans' },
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

export type ColorScheme = 'light' | 'dark';

export type Theme = {
  scheme: ColorScheme;
  colors: ColorTokens;
  spacing: typeof spacing;
  radius: typeof radius;
  fontFamily: typeof fontFamily;
  fontSize: typeof fontSize;
  shadow: typeof shadow;
  typography: typeof typography;
  layout: typeof layout;
};

const base = { spacing, radius, fontFamily, fontSize, shadow, typography, layout };
export const lightTheme: Theme = { scheme: 'light', colors, ...base };
export const darkTheme: Theme = { scheme: 'dark', colors: darkColors, ...base };

const ThemeContext = createContext<Theme>(lightTheme);

/** Provides the active theme (app/_layout.tsx resolves Light / Dark / System). */
export function ThemeProvider({ scheme, children }: { scheme: ColorScheme; children: React.ReactNode }) {
  return React.createElement(ThemeContext.Provider, { value: scheme === 'dark' ? darkTheme : lightTheme }, children);
}

/** The active theme; light outside a provider (e.g. the error boundary). */
export function useTheme(): Theme {
  return useContext(ThemeContext);
}

// makeStyles: build a StyleSheet from a factory that receives the theme. Rebuilt only when
// the scheme changes, so switching appearance restyles every mounted screen.
export function makeStyles<T extends StyleSheet.NamedStyles<T>>(
  factory: (t: Theme) => T | StyleSheet.NamedStyles<T>
): () => T {
  return function useStyles(): T {
    const theme = useTheme();
    return useMemo(() => StyleSheet.create(factory(theme) as T), [theme]);
  };
}
