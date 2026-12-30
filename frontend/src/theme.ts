import React, { createContext, useContext, useMemo } from 'react';
import { StyleSheet } from 'react-native';

// ============================================================================
// Vocabist — Playful Intelligence design system:
// Warm Ivory-Chalk daylight canvas (#FAF8F4), Deep Teal-Ink dark mode (#0C141D),
// Deep Lagoon Teal (#0E6B6E) primary, Coral-Tangerine (#C4410A / #FF6B35) energy,
// and Outfit geometric display + DM Sans learning body typography.
// Every colour on screen comes from these tokens via useTheme() / makeStyles().
// ============================================================================

export const palette = {
  teal: '#0E6B6E',
  tealDeep: '#08484A',
  coral: '#C4410A',
  coralBright: '#FF6B35',
  honey: '#B86207',
  honeyGlow: '#F4B942',
  canvas: '#FAF8F4',
  sand: '#EFECE4',
  mintTint: '#E2F2F0',
  ink: '#121923',
  slateMuted: '#4D596B',
} as const;

export const colors = {
  surface: palette.canvas,
  onSurface: palette.ink,
  surfaceSecondary: '#FFFFFF',
  onSurfaceSecondary: '#1D2736',
  surfaceTertiary: palette.sand,
  onSurfaceTertiary: '#3B4759',
  surfaceInverse: '#0D2B2E',
  onSurfaceInverse: palette.canvas,

  brand: palette.teal,
  onBrand: '#FFFFFF',
  brandPrimary: palette.teal,
  onBrandPrimary: '#FFFFFF',
  brandSecondary: '#CEE9E6',
  onBrandSecondary: '#09484A',
  brandTertiary: palette.mintTint,
  onBrandTertiary: '#0B5457',
  /** Energetic coral-tangerine accent for actions, spotlights, and streaks. */
  accent: palette.coral,
  onAccent: '#FFFFFF',

  success: '#09754E',
  onSuccess: '#FFFFFF',
  warning: '#9E4A03',
  onWarning: '#FFFFFF',
  error: '#C8213B',
  onError: '#FFFFFF',
  info: '#0B629D',
  onInfo: '#FFFFFF',

  border: '#E4DFD4',
  borderStrong: '#C5BEB0',
  divider: '#EAE5DC',
  muted: palette.slateMuted,

  // Tints for icon wells, callouts, and interactive states.
  successSoft: '#DEF5EB',
  warningSoft: '#FCECD9',
  onWarningSoft: '#7A3600',
  errorSoft: '#FFE5E9',
  onErrorSoft: '#8B1327',
  neutralSoft: palette.sand,
  /** Empty bar / track colour for progress indicators. */
  track: '#DFDBD0',
} as const;

export type ColorTokens = { [K in keyof typeof colors]: string };

/**
 * Dark scheme: deep teal-navy midnight (#0C141D, never pure black), warm bone ink,
 * luminous lagoon cyan-teal primary, and vivid coral-tangerine accent.
 * Every text pair >= 4.5:1 WCAG AA.
 */
export const darkColors: ColorTokens = {
  surface: '#0C141D',
  onSurface: '#F5F3EE',
  surfaceSecondary: '#131E2B',
  onSurfaceSecondary: '#E5E9F0',
  surfaceTertiary: '#1B2938',
  onSurfaceTertiary: '#BDCAE0',
  surfaceInverse: '#FAF8F4',
  onSurfaceInverse: '#121923',

  brand: '#4FD1C5',
  onBrand: '#062224',
  brandPrimary: '#4FD1C5',
  onBrandPrimary: '#062224',
  brandSecondary: '#173D42',
  onBrandSecondary: '#B4F4ED',
  brandTertiary: '#133136',
  onBrandTertiary: '#9CECE3',
  accent: '#FF8147',
  onAccent: '#1E0B02',

  success: '#38D399',
  onSuccess: '#05261A',
  warning: '#F7B348',
  onWarning: '#241302',
  error: '#FF6E83',
  onError: '#2B060D',
  info: '#5CC9F5',
  onInfo: '#05202E',

  border: '#233345',
  borderStrong: '#354C66',
  divider: '#1C2A39',
  muted: '#9BAAB9',

  successSoft: '#103327',
  warningSoft: '#36240E',
  onWarningSoft: '#FFD99E',
  errorSoft: '#3A1620',
  onErrorSoft: '#FFC4CE',
  neutralSoft: '#1B2938',
  track: '#223244',
};

/**
 * Semantic CEFR band palettes:
 *   A (Foundations) -> Lagoon Teal
 *   B (Intermediate/Fluent) -> Sapphire Indigo
 *   C (Advanced/Mastery) -> Terracotta Coral
 */
export const cefrTones = {
  light: {
    A: { bg: '#DCF2EE', ink: '#0A5457', accent: '#0E6B6E' },
    B: { bg: '#E1EAFF', ink: '#1B3F9E', accent: '#2957C9' },
    C: { bg: '#FFE8DC', ink: '#A33408', accent: '#E0531C' },
  },
  dark: {
    A: { bg: '#113337', ink: '#7EE8DF', accent: '#4FD1C5' },
    B: { bg: '#192A4E', ink: '#9CBFFF', accent: '#75A3FF' },
    C: { bg: '#3C2014', ink: '#FFB391', accent: '#FF8147' },
  },
} as const;

/**
 * Colour-blocked open stage tokens so screens can drop white card borders in favour
 * of cohesive, full-bleed tinted heroes and tonal sections.
 */
export const stageTones = {
  light: {
    heroBg: '#0E6B6E',
    heroInk: '#FFFFFF',
    heroMuted: '#D1ECE9',
    heroTrack: '#1F8588',
    heroProgress: '#F4B942',
    heroCtaBg: '#FF6B35',
    heroCtaLip: '#B93B0C',
    heroCtaInk: '#FFFFFF',
    wordBg: '#E3F1EF',
    wordBorder: '#C3E1DD',
    wordInk: '#0A3B3D',
    wordMuted: '#2B5B5E',
    arcadeBg: '#D94D16',
    arcadeInk: '#FFFFFF',
    streakBg: '#FEF0D6',
    streakInk: '#8C4303',
    highlightBg: '#FFE2D1',
    highlightInk: '#9E3405',
  },
  dark: {
    heroBg: '#103438',
    heroInk: '#F5F3EE',
    heroMuted: '#A8DBD6',
    heroTrack: '#1D5257',
    heroProgress: '#F4B942',
    heroCtaBg: '#FF7847',
    heroCtaLip: '#BD4214',
    heroCtaInk: '#1A0A03',
    wordBg: '#132A2F',
    wordBorder: '#234B52',
    wordInk: '#F5F3EE',
    wordMuted: '#9FD3CE',
    arcadeBg: '#4A2112',
    arcadeInk: '#FFD4BF',
    streakBg: '#36240E',
    streakInk: '#FFD99E',
    highlightBg: '#4A2314',
    highlightInk: '#FFB694',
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
  lg: 22,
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
  '4xl': 42,
} as const;

export const shadow = {
  sm: {
    shadowColor: '#121923',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.04,
    shadowRadius: 6,
    elevation: 1,
  },
  md: {
    shadowColor: '#121923',
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.07,
    shadowRadius: 16,
    elevation: 3,
  },
  lg: {
    shadowColor: '#121923',
    shadowOffset: { width: 0, height: 12 },
    shadowOpacity: 0.1,
    shadowRadius: 28,
    elevation: 5,
  },
} as const;

/**
 * Type scale. Use these presets through <AppText variant="..."> instead of
 * picking sizes per screen, so every destination shares one hierarchy.
 * Display and heading presets use Outfit geometric display typography; body,
 * labels, definitions and controls use DM Sans.
 */
export const typography = {
  brand: { size: 34, lineHeight: 40, weight: 'bold', family: 'display' },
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
  stage: (typeof stageTones)[ColorScheme];
  spacing: typeof spacing;
  radius: typeof radius;
  fontFamily: typeof fontFamily;
  fontSize: typeof fontSize;
  shadow: typeof shadow;
  typography: typeof typography;
  layout: typeof layout;
};

const base = { spacing, radius, fontFamily, fontSize, shadow, typography, layout };
export const lightTheme: Theme = { scheme: 'light', colors, stage: stageTones.light, ...base };
export const darkTheme: Theme = { scheme: 'dark', colors: darkColors, stage: stageTones.dark, ...base };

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
  factory: (theme: Theme) => T,
): () => T {
  const cache = new Map<ColorScheme, T>();
  return () => {
    const theme = useTheme();
    return useMemo(() => {
      let s = cache.get(theme.scheme);
      if (!s) {
        s = StyleSheet.create(factory(theme));
        cache.set(theme.scheme, s);
      }
      return s;
    }, [theme]);
  };
}
