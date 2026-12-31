import React from 'react';
import Svg, { Circle, G, Path, Rect, Text as SvgText } from 'react-native-svg';
import { cefrTones, useTheme } from '@/src/theme';

/**
 * Hero geometric vector visual for Welcome: tactile stacked vocabulary cards
 * showing headword, IPA phonetics, CEFR badge, and active mastery progress
 * in theme tokens only (no mountains, decorative books, or constellations).
 */
export function WelcomeArtwork({ width, height }: { width: number; height: number }) {
  const { colors, scheme } = useTheme();
  if (width <= 0 || height <= 0) return null;

  const cefrB = cefrTones[scheme].B;
  const cefrA = cefrTones[scheme].A;
  const cefrC = cefrTones[scheme].C;
  const compact = height < 165;

  const cardSurface = colors.surfaceSecondary;
  const backSurface = colors.surfaceTertiary;
  const border = colors.border;
  const borderStrong = colors.borderStrong;
  const ink = colors.onSurface;
  const muted = colors.muted;
  const brand = colors.brand;
  const accent = scheme === 'dark' ? '#FF8747' : '#FF6B2C';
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
        <Rect x={48} y={10} width={244} height={8} rx={4} fill={brand} />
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
      <Rect x={52} y={30} width={236} height={194} rx={22} fill={brand} opacity={scheme === 'dark' ? 0.25 : 0.14} />

      {/* Center hero vocabulary object card */}
      <Rect x={50} y={20} width={240} height={196} rx={22} fill={cardSurface} stroke={borderStrong} strokeWidth={1.8} />
      <Rect x={50} y={20} width={240} height={10} rx={5} fill={brand} />

      {/* Card header tags */}
      <Rect x={68} y={44} width={42} height={22} rx={7} fill={cefrB.bg} />
      <SvgText x={89} y={59} fontFamily={svgFont} fontSize={11} fontWeight="700" fill={cefrB.ink} textAnchor="middle">B2</SvgText>
      <Rect x={116} y={44} width={74} height={22} rx={7} fill={colors.surfaceTertiary} />
      <SvgText x={153} y={59} fontFamily={svgFont} fontSize={10.5} fontWeight="600" fill={muted} textAnchor="middle">adjective</SvgText>

      {/* Verified mastery badge */}
      <Circle cx={258} cy={55} r={14} fill={colors.successSoft} />
      <Path d="M252 55 L256.5 59.5 L265 50.5" stroke={success} strokeWidth={2.6} fill="none" strokeLinecap="round" strokeLinejoin="round" />

      {/* Headword & Phonetics */}
      <SvgText x={68} y={98} fontFamily={svgFont} fontSize={30} fontWeight="700" fill={ink}>resilient</SvgText>
      <SvgText x={68} y={119} fontFamily={svgFont} fontSize={12.5} fontWeight="500" fill={muted}>/rɪˈzɪl.i.ənt/</SvgText>

      {/* Definition preview line & contextual quote bar */}
      <Rect x={68} y={134} width={3} height={24} rx={1.5} fill={accent} />
      <SvgText x={79} y={145} fontFamily={svgFont} fontSize={11.5} fontWeight="600" fill={ink}>Able to recover quickly</SvgText>
      <SvgText x={79} y={159} fontFamily={svgFont} fontSize={10.5} fontWeight="400" fill={muted}>from difficulty or change</SvgText>

      {/* Recall meter */}
      <SvgText x={68} y={182} fontFamily={svgFont} fontSize={10} fontWeight="600" fill={muted}>RECALL STRENGTH</SvgText>
      <SvgText x={272} y={182} fontFamily={svgFont} fontSize={10} fontWeight="700" fill={brand} textAnchor="end">ACTIVE</SvgText>
      <Rect x={68} y={190} width={204} height={8} rx={4} fill={colors.track} />
      <Rect x={68} y={190} width={152} height={8} rx={4} fill={brand} />
      <Circle cx={222} cy={194} r={6} fill={accent} stroke={cardSurface} strokeWidth={2} />

      {/* Geometric corner sparks */}
      <Rect x={38} y={16} width={10} height={10} rx={3} fill={accent} transform="rotate(20 43 21)" />
      <Circle cx={304} cy={28} r={5} fill={brand} opacity={0.85} />
      <Circle cx={292} cy={222} r={4} fill={accent} opacity={0.85} />
    </Svg>
  );
}
