/**
 * Learn New Words intro artwork: three stacked word cards (meaning "Aa", pronunciation sound
 * wave, example quotation marks), drawn with react-native-svg in theme colours only (midnight
 * navy, muted gold, ivory surfaces and their dark-mode equivalents), so it follows dark mode and
 * needs no image files. Decorative: hidden from screen readers.
 */
import React from 'react';
import Svg, { Circle, G, Line, Path, Rect, Text as SvgText } from 'react-native-svg';
import { useTheme } from '@/src/theme';

export function IntroIllustration({ height = 128 }: { height?: number }) {
  const { colors } = useTheme();
  const ink = colors.brand;
  const gold = colors.accent;
  const card = colors.surfaceSecondary;
  const back = colors.surfaceTertiary;
  const line = colors.border;
  const width = (height * 300) / 128;
  return (
    <Svg width={width} height={height} viewBox="0 0 300 128" accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
      testID="intro-illustration">
      {/* back card: example */}
      <G transform="rotate(-8 92 70)">
        <Rect x={40} y={26} width={104} height={76} rx={12} fill={back} stroke={line} strokeWidth={1.5} />
        <Path d="M60 50 q-6 0 -6 8 v8 h10 v-10 h-5 q0 -4 4 -4 Z M78 50 q-6 0 -6 8 v8 h10 v-10 h-5 q0 -4 4 -4 Z" fill={gold} />
        <Line x1={58} y1={80} x2={126} y2={80} stroke={line} strokeWidth={3} strokeLinecap="round" />
        <Line x1={58} y1={89} x2={110} y2={89} stroke={line} strokeWidth={3} strokeLinecap="round" />
      </G>
      {/* front card: meaning */}
      <Rect x={98} y={14} width={110} height={92} rx={14} fill={card} stroke={ink} strokeWidth={1.6} />
      <SvgText x={116} y={60} fontSize={30} fontWeight="700" fill={ink}>Aa</SvgText>
      <Line x1={116} y1={74} x2={188} y2={74} stroke={gold} strokeWidth={3} strokeLinecap="round" />
      <Line x1={116} y1={86} x2={174} y2={86} stroke={line} strokeWidth={3} strokeLinecap="round" />
      <Line x1={116} y1={96} x2={160} y2={96} stroke={line} strokeWidth={3} strokeLinecap="round" />
      {/* right card: pronunciation */}
      <G transform="rotate(8 236 70)">
        <Rect x={196} y={30} width={84} height={72} rx={12} fill={back} stroke={line} strokeWidth={1.5} />
        <Path d="M214 60 h6 l8 -7 v22 l-8 -7 h-6 Z" fill={ink} />
        <Path d="M234 56 q5 5 0 10" stroke={gold} strokeWidth={2.4} fill="none" strokeLinecap="round" />
        <Path d="M240 51 q10 10 0 20" stroke={gold} strokeWidth={2.4} fill="none" strokeLinecap="round" />
        <Line x1={214} y1={88} x2={262} y2={88} stroke={line} strokeWidth={3} strokeLinecap="round" />
      </G>
      {/* small accents */}
      <Circle cx={28} cy={22} r={4} fill={gold} />
      <Circle cx={286} cy={16} r={3} fill={ink} opacity={0.5} />
      <Circle cx={22} cy={108} r={2.5} fill={ink} opacity={0.4} />
    </Svg>
  );
}
