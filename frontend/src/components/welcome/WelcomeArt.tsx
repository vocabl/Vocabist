import React from 'react';
import Svg, { Circle, G, Path, Rect, Text as SvgText } from 'react-native-svg';
import { cefrTones, stageTones, useTheme } from '@/src/theme';

/**
 * Playful Intelligence Welcome artwork: tactile stacked vocabulary studio cards
 * highlighting CEFR levels, IPA phonetics, highlighted context phrase, and active
 * recall progress using pure theme tokens.
 */
export function WelcomeArtwork({ width, height }: { width: number; height: number }) {
  const { colors, scheme } = useTheme();
  if (width <= 0 || height <= 0) return null;

  const cefrB = cefrTones[scheme].B;
  const cefrA = cefrTones[scheme].A;
  const cefrC = cefrTones[scheme].C;
  const stage = stageTones[scheme];
  const compact = height < 165;

  const cardSurface = colors.surfaceSecondary;
  const backSurface = colors.surfaceTertiary;
  const border = colors.border;
  const borderStrong = colors.borderStrong;
  const ink = colors.onSurface;
  const muted = colors.muted;
  const brand = colors.brand;
  const accent = stage.heroCtaBg;
  const gold = stage.heroProgress;
  const success = colors.success;

  const svgFont = 'DM Sans, Outfit, -apple-system, BlinkMacSystemFont, sans-serif';

  if (compact) {
    return (
      <Svg
        width={width}
        height={height}
        viewBox="0 0 340 160"
        preserveAspectRatio="xMidYMid meet"
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
        testID="welcome-artwork"
      >
        <G transform="rotate(-7 54 88)">
          <Rect x={10} y={26} width={92} height={110} rx={16} fill={backSurface} stroke={border} strokeWidth={1.5} />
          <Rect x={20} y={40} width={30} height={16} rx={5} fill={cefrA.bg} />
          <SvgText x={35} y={52} fontFamily={svgFont} fontSize={9} fontWeight="700" fill={cefrA.ink} textAnchor="middle">B1</SvgText>
        </G>
        <G transform="rotate(7 286 88)">
          <Rect x={238} y={26} width={92} height={110} rx={16} fill={backSurface} stroke={border} strokeWidth={1.5} />
          <Rect x={290} y={40} width={30} height={16} rx={5} fill={cefrC.bg} />
          <SvgText x={305} y={52} fontFamily={svgFont} fontSize={9} fontWeight="700" fill={cefrC.ink} textAnchor="middle">C1</SvgText>
        </G>
        <Rect x={48} y={10} width={244} height={134} rx={20} fill={cardSurface} stroke={borderStrong} strokeWidth={1.5} />
        <Rect x={48} y={10} width={244} height={9} rx={4} fill={brand} />
        <Rect x={66} y={32} width={40} height={22} rx={7} fill={cefrB.bg} />
        <SvgText x={86} y={47} fontFamily={svgFont} fontSize={11} fontWeight="700" fill={cefrB.ink} textAnchor="middle">B2</SvgText>
        <Circle cx={264} cy={43} r={14} fill={colors.successSoft} />
        <Path d="M258 43 L262.5 47.5 L271 38.5" stroke={success} strokeWidth={2.5} fill="none" strokeLinecap="round" strokeLinejoin="round" />
        <SvgText x={66} y={84} fontFamily={svgFont} fontSize={26} fontWeight="700" fill={ink}>resilient</SvgText>
        <SvgText x={66} y={104} fontFamily={svgFont} fontSize={12} fontWeight="500" fill={muted}>/rɪˈzɪl.i.ənt/ · adjective</SvgText>
        <Rect x={66} y={118} width={174} height={6} rx={3} fill={colors.track} />
        <Rect x={66} y={118} width={128} height={6} rx={3} fill={brand} />
        <Circle cx={196} cy={121} r={5} fill={accent} />
      </Svg>
    );
  }

  return (
    <Svg
      width={width}
      height={height}
      viewBox="0 0 340 242"
      preserveAspectRatio="xMidYMid meet"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      testID="welcome-artwork"
    >
      {/* Subtle geometric studio marks (intentional, clean, zero floating blobs) */}
      <Circle cx={288} cy={22} r={5} fill={gold} />
      <Rect x={48} y={16} width={12} height={12} rx={3} transform="rotate(15 54 22)" fill={accent} />
      <Circle cx={276} cy={224} r={4} fill={brand} opacity={0.85} />

      {/* Left-tilted context card behind */}
      <G transform="rotate(-8 66 128)">
        <Rect x={4} y={44} width={136} height={156} rx={18} fill={backSurface} stroke={border} strokeWidth={1.5} />
        <Rect x={14} y={60} width={34} height={20} rx={6} fill={cefrA.bg} />
        <SvgText x={31} y={74} fontFamily={svgFont} fontSize={10} fontWeight="700" fill={cefrA.ink} textAnchor="middle">B1</SvgText>
        <SvgText x={14} y={102} fontFamily={svgFont} fontSize={15} fontWeight="700" fill={ink}>vivid</SvgText>
        <Rect x={14} y={116} width={84} height={6} rx={3} fill={borderStrong} opacity={0.65} />
        <Rect x={14} y={129} width={64} height={6} rx={3} fill={borderStrong} opacity={0.45} />
        <Rect x={14} y={158} width={32} height={16} rx={8} fill={cefrA.bg} />
        <Circle cx={22} cy={166} r={3} fill={cefrA.ink} />
        <Rect x={28} y={164} width={12} height={4} rx={2} fill={cefrA.ink} opacity={0.8} />
      </G>

      {/* Right-tilted recall card behind */}
      <G transform="rotate(8 274 128)">
        <Rect x={200} y={48} width={136} height={152} rx={18} fill={backSurface} stroke={border} strokeWidth={1.5} />
        <Rect x={286} y={64} width={38} height={20} rx={6} fill={cefrC.bg} />
        <SvgText x={305} y={78} fontFamily={svgFont} fontSize={10} fontWeight="700" fill={cefrC.ink} textAnchor="middle">C1</SvgText>
        <SvgText x={324} y={106} fontFamily={svgFont} fontSize={15} fontWeight="700" fill={ink} textAnchor="end">apt</SvgText>
        <Rect x={236} y={120} width={88} height={6} rx={3} fill={borderStrong} opacity={0.65} />
        <Rect x={256} y={133} width={68} height={6} rx={3} fill={borderStrong} opacity={0.45} />
        <Rect x={294} y={158} width={32} height={16} rx={8} fill={cefrC.bg} />
        <Rect x={300} y={164} width={12} height={4} rx={2} fill={cefrC.ink} opacity={0.8} />
        <Circle cx={318} cy={166} r={3} fill={cefrC.ink} />
      </G>

      {/* Tactile bottom anchor shadow slab */}
      <Rect x={54} y={32} width={232} height={192} rx={22} fill={border} opacity={scheme === 'dark' ? 0.35 : 0.75} />

      {/* Center hero vocabulary studio card */}
      <Rect x={50} y={24} width={240} height={192} rx={22} fill={cardSurface} stroke={borderStrong} strokeWidth={1.5} />
      <Rect x={50} y={24} width={240} height={10} rx={5} fill={brand} />

      {/* CEFR + POS tags + mastered check */}
      <Rect x={68} y={48} width={40} height={22} rx={7} fill={cefrB.bg} />
      <SvgText x={88} y={63} fontFamily={svgFont} fontSize={11} fontWeight="700" fill={cefrB.ink} textAnchor="middle">B2</SvgText>
      <Rect x={115} y={48} width={68} height={22} rx={7} fill={colors.surfaceTertiary} />
      <SvgText x={149} y={63} fontFamily={svgFont} fontSize={10.5} fontWeight="500" fill={muted} textAnchor="middle">adjective</SvgText>

      <Circle cx={256} cy={59} r={14} fill={colors.successSoft} />
      <Path d="M250 59 L254.5 63.5 L263 54.5" stroke={success} strokeWidth={2.5} fill="none" strokeLinecap="round" strokeLinejoin="round" />

      {/* Main headword & IPA */}
      <SvgText x={68} y={102} fontFamily={svgFont} fontSize={28} fontWeight="700" fill={ink}>resilient</SvgText>
      <SvgText x={68} y={121} fontFamily={svgFont} fontSize={12} fontWeight="500" fill={muted}>/rɪˈzɪl.i.ənt/</SvgText>

      {/* Highlighted contextual meaning bar */}
      <Rect x={68} y={136} width={3.5} height={28} rx={2} fill={accent} />
      <Rect x={79} y={135} width={174} height={16} rx={4} fill={stage.highlightBg} />
      <SvgText x={83} y={147} fontFamily={svgFont} fontSize={11.5} fontWeight="600" fill={stage.highlightInk}>Able to bounce back quickly</SvgText>
      <SvgText x={79} y={163} fontFamily={svgFont} fontSize={11} fill={muted}>from difficult conditions</SvgText>

      {/* Active recall momentum track */}
      <SvgText x={68} y={184} fontFamily={svgFont} fontSize={10} fontWeight="600" fill={muted}>RECALL STRENGTH</SvgText>
      <SvgText x={270} y={184} fontFamily={svgFont} fontSize={10} fontWeight="700" fill={brand} textAnchor="end">ACTIVE</SvgText>
      <Rect x={68} y={193} width={202} height={7} rx={3.5} fill={colors.track} />
      <Rect x={68} y={193} width={150} height={7} rx={3.5} fill={brand} />
      <Circle cx={220} cy={196.5} r={5.5} fill={accent} stroke={cardSurface} strokeWidth={1.5} />
    </Svg>
  );
}
