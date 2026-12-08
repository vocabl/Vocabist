/**
 * Vector artwork for the welcome screen only (app/(auth)/welcome.tsx): the Vocabist mark,
 * the Discover / Recall / Master icons and the mountain-at-sunrise illustration.
 * Drawn here with react-native-svg (already a dependency), so it stays sharp at any size
 * and needs no image files. Palette: midnight navy, muted gold, warm ivory, pale blue-grey,
 * and tints of those four only.
 */
import React from 'react';
import Svg, { Circle, Defs, G, Line, LinearGradient, Path, Rect, Stop } from 'react-native-svg';

export const WELCOME_COLORS = {
  navy: '#0B2545',
  gold: '#D08A2B',
  ivory: '#F8F4EA',
  blueGrey: '#E2E8F0',
  // tints of the palette (navy over ivory), used for secondary text and far mountains
  navySoft: '#44546D',
  navyMist: '#8792A5',
  greyDeep: '#C4CDDA',
} as const;

const C = WELCOME_COLORS;

/** The Vocabist mark: an open book whose pages meet in a V, under a rising gold sun. */
export function VocabistMark({ size = 64 }: { size?: number }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 64 64">
      <Rect x={0} y={0} width={64} height={64} rx={17} fill={C.navy} />
      <Circle cx={32} cy={18} r={4.2} fill={C.gold} />
      <Path d="M32 26 C26 22 19 21.5 13 23 L13 44 C19 42.5 26 43 32 47 Z" fill="none" stroke={C.gold}
            strokeWidth={2.4} strokeLinejoin="round" />
      <Path d="M32 26 C38 22 45 21.5 51 23 L51 44 C45 42.5 38 43 32 47 Z" fill="none" stroke={C.ivory}
            strokeWidth={2.4} strokeLinejoin="round" />
      <Line x1={32} y1={26} x2={32} y2={47} stroke={C.ivory} strokeWidth={1.6} strokeLinecap="round" />
    </Svg>
  );
}

type IconProps = { size?: number };

/** Discover: a compass. */
export function DiscoverIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Circle cx={12} cy={12} r={8.5} fill="none" stroke={C.navy} strokeWidth={1.6} />
      <Path d="M12 6.2 L14.1 12 L12 17.8 L9.9 12 Z" fill={C.gold} />
      <Path d="M12 12 L14.1 12 L12 17.8 Z" fill={C.navy} />
      <Circle cx={12} cy={12} r={1.1} fill={C.ivory} />
    </Svg>
  );
}

/** Recall: an open book with a returning arrow. */
export function RecallIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Path d="M12 8 C9.5 6.6 6.5 6.4 4 7 L4 17 C6.5 16.4 9.5 16.6 12 18 C14.5 16.6 17.5 16.4 20 17 L20 7 C17.5 6.4 14.5 6.6 12 8 Z"
            fill="none" stroke={C.navy} strokeWidth={1.6} strokeLinejoin="round" />
      <Line x1={12} y1={8} x2={12} y2={18} stroke={C.navy} strokeWidth={1.4} />
      <Path d="M7 3.6 A6.5 6.5 0 0 1 17 3.6" fill="none" stroke={C.gold} strokeWidth={1.6} strokeLinecap="round" />
      <Path d="M17.6 1.6 L17.2 4.2 L14.7 3.6" fill="none" stroke={C.gold} strokeWidth={1.6} strokeLinecap="round"
            strokeLinejoin="round" />
    </Svg>
  );
}

/** Master: a summit with a flag. */
export function MasterIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Path d="M2.8 19.5 L9.6 9.2 L12.8 13.6 L15.2 10.6 L21.2 19.5 Z" fill="none" stroke={C.navy} strokeWidth={1.6}
            strokeLinejoin="round" />
      <Line x1={9.6} y1={9.2} x2={9.6} y2={3.4} stroke={C.navy} strokeWidth={1.4} strokeLinecap="round" />
      <Path d="M9.6 3.4 L14 4.8 L9.6 6.2 Z" fill={C.gold} />
    </Svg>
  );
}

/**
 * Mountains at sunrise with a compass in the sky and an open book in the foreground.
 * Fills its box; the scene is anchored to the bottom and cropped at the sides or top
 * (preserveAspectRatio "xMidYMax slice"), so it suits narrow and wide screens alike.
 */
export function SunriseIllustration({ width, height }: { width: number; height: number }) {
  return (
    <Svg width={width} height={height} viewBox="0 0 360 240" preserveAspectRatio="xMidYMax slice">
      <Defs>
        <LinearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor={C.blueGrey} />
          <Stop offset="1" stopColor={C.ivory} />
        </LinearGradient>
      </Defs>
      <Rect x={0} y={0} width={360} height={240} fill="url(#sky)" />

      {/* compass rose, faint, upper right */}
      <G opacity={0.45}>
        <Circle cx={300} cy={52} r={17} fill="none" stroke={C.gold} strokeWidth={1} />
        <Circle cx={300} cy={52} r={12.5} fill="none" stroke={C.gold} strokeWidth={0.6} />
        <Path d="M300 33 L303 52 L300 71 L297 52 Z" fill={C.gold} />
        <Path d="M281 52 L300 49.6 L319 52 L300 54.4 Z" fill={C.gold} opacity={0.6} />
      </G>

      {/* the rising sun */}
      <Circle cx={168} cy={150} r={54} fill="none" stroke={C.gold} strokeWidth={0.8} opacity={0.25} />
      <Circle cx={168} cy={150} r={44} fill="none" stroke={C.gold} strokeWidth={0.8} opacity={0.35} />
      <Circle cx={168} cy={150} r={33} fill={C.gold} />
      <G stroke={C.gold} strokeWidth={1.2} strokeLinecap="round" opacity={0.45}>
        <Line x1={168} y1={86} x2={168} y2={74} />
        <Line x1={122} y1={104} x2={114} y2={96} />
        <Line x1={214} y1={104} x2={222} y2={96} />
        <Line x1={102} y1={140} x2={90} y2={138} />
        <Line x1={234} y1={140} x2={246} y2={138} />
      </G>

      {/* far range */}
      <Path d="M0 168 L38 140 L66 152 L104 118 L140 146 L170 128 L206 150 L246 112 L284 142 L318 126 L360 150 L360 240 L0 240 Z"
            fill={C.greyDeep} />
      {/* morning mist */}
      <Rect x={0} y={160} width={360} height={14} fill={C.ivory} opacity={0.55} />
      {/* middle range */}
      <Path d="M0 192 L44 160 L78 178 L120 142 L158 176 L196 158 L238 186 L280 150 L322 178 L360 166 L360 240 L0 240 Z"
            fill={C.navyMist} />
      {/* near peak, sunlit edge in gold */}
      <Path d="M0 214 L60 190 L118 156 L150 176 L178 166 L232 204 L290 182 L360 206 L360 240 L0 240 Z" fill={C.navy} />
      <Path d="M118 156 L150 176 L178 166 L196 179" fill="none" stroke={C.gold} strokeWidth={1.6}
            strokeLinejoin="round" strokeLinecap="round" opacity={0.85} />
      <Path d="M290 182 L318 191" fill="none" stroke={C.gold} strokeWidth={1.2} strokeLinecap="round" opacity={0.6} />

      {/* foreground ledge with an open book */}
      <Path d="M0 232 C60 220 120 222 176 228 C232 234 300 226 360 220 L360 240 L0 240 Z" fill={C.navy} opacity={0.92} />
      <G>
        <Path d="M68 214 C62 210 52 209.5 44 211 L44 223 C52 221.5 62 222 68 226 Z" fill={C.ivory} stroke={C.gold} strokeWidth={1} />
        <Path d="M68 214 C74 210 84 209.5 92 211 L92 223 C84 221.5 74 222 68 226 Z" fill={C.ivory} stroke={C.gold} strokeWidth={1} />
        <Line x1={68} y1={214} x2={68} y2={226} stroke={C.gold} strokeWidth={1} />
        <G stroke={C.navyMist} strokeWidth={0.6} opacity={0.7}>
          <Line x1={49} y1={215} x2={63} y2={215.6} />
          <Line x1={49} y1={218} x2={63} y2={218.6} />
          <Line x1={73} y1={215.6} x2={87} y2={215} />
          <Line x1={73} y1={218.6} x2={87} y2={218} />
        </G>
      </G>
    </Svg>
  );
}
