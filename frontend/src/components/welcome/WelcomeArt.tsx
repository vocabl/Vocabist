/**
 * Vector artwork for the welcome screen only (app/(auth)/welcome.tsx).
 * Replaces the generic mountain-at-sunrise scene with an editorial Vocabist lexicon
 * visual identity built around language, typography, semantic word connections, and
 * spaced-recall rhythm.
 * Drawn with react-native-svg (no gradients, no image files). Strictly uses the
 * locked Vocabist palette: midnight navy, muted gold, warm ivory, pale blue-grey,
 * and their approved tints.
 */
import React from 'react';
import Svg, { Circle, G, Line, Path, Rect } from 'react-native-svg';

export const WELCOME_COLORS = {
  navy: '#0B2545',
  gold: '#D08A2B',
  ivory: '#F8F4EA',
  blueGrey: '#E2E8F0',
  // approved tints of the palette
  navySoft: '#44546D',
  navyMist: '#8792A5',
  greyDeep: '#C4CDDA',
} as const;

const C = WELCOME_COLORS;

type IconProps = { size?: number };

/** Discover: an open lexicon folio with a gold reading rule. */
export function DiscoverIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Path
        d="M4.2 6.8 C7 5.8 9.8 6 12 7.5 C14.2 6 17 5.8 19.8 6.8 L19.8 17.8 C17 16.9 14.2 17.1 12 18.6 C9.8 17.1 7 16.9 4.2 17.8 Z"
        fill="none"
        stroke={C.navy}
        strokeWidth={1.6}
        strokeLinejoin="round"
      />
      <Line x1={12} y1={7.5} x2={12} y2={18.6} stroke={C.navy} strokeWidth={1.3} />
      <Line x1={6.6} y1={10.2} x2={9.8} y2={10.5} stroke={C.gold} strokeWidth={1.5} strokeLinecap="round" />
      <Line x1={6.6} y1={13.2} x2={9.8} y2={13.5} stroke={C.navyMist} strokeWidth={1.2} strokeLinecap="round" />
      <Line x1={14.2} y1={10.5} x2={17.4} y2={10.2} stroke={C.navyMist} strokeWidth={1.2} strokeLinecap="round" />
      <Circle cx={15.8} cy={13.3} r={1.2} fill={C.gold} />
    </Svg>
  );
}

/** Recall: twin layered index cards with a returning spaced-review arc. */
export function RecallIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Rect
        x={4.2}
        y={8.4}
        width={11.8}
        height={10.4}
        rx={2.2}
        fill={C.ivory}
        stroke={C.navyMist}
        strokeWidth={1.3}
      />
      <Rect
        x={7.8}
        y={5.4}
        width={12}
        height={10.4}
        rx={2.2}
        fill={C.blueGrey}
        stroke={C.navy}
        strokeWidth={1.6}
      />
      <Line x1={10.4} y1={9.4} x2={17.2} y2={9.4} stroke={C.navy} strokeWidth={1.4} strokeLinecap="round" />
      <Line x1={10.4} y1={12.3} x2={14.8} y2={12.3} stroke={C.gold} strokeWidth={1.4} strokeLinecap="round" />
      <Path
        d="M5.2 5.9 A6.4 6.4 0 0 1 11.4 2.5"
        fill="none"
        stroke={C.gold}
        strokeWidth={1.5}
        strokeLinecap="round"
      />
      <Path
        d="M9.6 1.7 L11.8 2.6 L10.2 4.3"
        fill="none"
        stroke={C.gold}
        strokeWidth={1.4}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

/** Master: ascending editorial mastery bars crowned with a gold diamond. */
export function MasterIcon({ size = 24 }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <Line x1={4} y1={19} x2={20} y2={19} stroke={C.navyMist} strokeWidth={1.2} strokeLinecap="round" />
      <Rect x={5.4} y={13.2} width={3.2} height={5.8} rx={1} fill={C.navyMist} opacity={0.65} />
      <Rect x={10.4} y={10.2} width={3.2} height={8.8} rx={1} fill={C.navySoft} />
      <Rect x={15.4} y={6.6} width={3.2} height={12.4} rx={1} fill={C.navy} />
      <Path d="M17 2.2 L18.9 4.1 L17 6 L15.1 4.1 Z" fill={C.gold} />
    </Svg>
  );
}

/**
 * Editorial Lexicon Plate background: midnight navy canvas with fine gold folio rules,
 * corner registration ticks, subtle typographic guide lines, semantic word-relationship
 * constellation curves, and a spaced-recall cadence bar rhythm at the base.
 * Paired with crisp Cormorant Garamond / DM Sans specimen typography in welcome.tsx.
 */
export function LexiconArtwork({ width, height, showSpecimenRules = true }: { width: number; height: number; showSpecimenRules?: boolean }) {
  return (
    <Svg width={width} height={height} viewBox="0 0 360 280" preserveAspectRatio="xMidYMid slice">
      {/* Deep midnight navy folio ground */}
      <Rect x={0} y={0} width={360} height={280} fill={C.navy} />

      {/* Quiet concentric semantic arcs centred on the specimen card */}
      <G fill="none" stroke={C.navyMist} strokeWidth={0.75}>
        <Circle cx={180} cy={128} r={96} opacity={0.22} />
        <Circle cx={180} cy={128} r={134} opacity={0.14} strokeDasharray="3 5" />
        <Circle cx={180} cy={128} r={174} opacity={0.08} />
      </G>

      {/* Architectural editorial grid lines */}
      <G stroke={C.navyMist} strokeWidth={0.6} opacity={0.14}>
        <Line x1={0} y1={52} x2={360} y2={52} />
        <Line x1={0} y1={204} x2={360} y2={204} />
        <Line x1={60} y1={0} x2={60} y2={280} />
        <Line x1={300} y1={0} x2={300} y2={280} />
      </G>

      {/* Inner folio hairline frame with refined corner registration marks */}
      <Rect
        x={14}
        y={14}
        width={332}
        height={252}
        rx={16}
        fill="none"
        stroke={C.gold}
        strokeWidth={0.8}
        opacity={0.38}
      />
      <G stroke={C.gold} strokeWidth={1.3} strokeLinecap="round" opacity={0.85}>
        {/* Top-left */}
        <Line x1={22} y1={28} x2={22} y2={22} />
        <Line x1={22} y1={22} x2={28} y2={22} />
        {/* Top-right */}
        <Line x1={332} y1={22} x2={338} y2={22} />
        <Line x1={338} y1={22} x2={338} y2={28} />
        {/* Bottom-left */}
        <Line x1={22} y1={252} x2={22} y2={258} />
        <Line x1={22} y1={258} x2={28} y2={258} />
        {/* Bottom-right */}
        <Line x1={332} y1={258} x2={338} y2={258} />
        <Line x1={338} y1={258} x2={338} y2={252} />
      </G>

      {/* Word-relationship constellation links from central folio to satellite nodes */}
      <G fill="none" strokeLinecap="round">
        <Path d="M126 104 C98 92 84 82 66 76" stroke={C.gold} strokeWidth={1.05} opacity={0.62} />
        <Path d="M234 104 C262 92 276 82 294 76" stroke={C.greyDeep} strokeWidth={0.9} opacity={0.38} />
        <Path d="M126 154 C98 164 82 170 64 178" stroke={C.greyDeep} strokeWidth={0.9} opacity={0.38} />
        <Path d="M234 154 C262 164 278 170 296 178" stroke={C.gold} strokeWidth={1.05} opacity={0.62} />
      </G>

      {/* Satellite relationship nodes */}
      <G>
        <Circle cx={64} cy={75} r={4.5} fill={C.gold} />
        <Circle cx={64} cy={75} r={9} fill="none" stroke={C.gold} strokeWidth={0.8} opacity={0.4} />

        <Circle cx={296} cy={75} r={4} fill={C.ivory} opacity={0.85} />
        <Circle cx={296} cy={75} r={8.5} fill="none" stroke={C.blueGrey} strokeWidth={0.8} opacity={0.3} />

        <Circle cx={62} cy={179} r={4} fill={C.ivory} opacity={0.85} />
        <Circle cx={62} cy={179} r={8.5} fill="none" stroke={C.blueGrey} strokeWidth={0.8} opacity={0.3} />

        <Circle cx={298} cy={179} r={4.5} fill={C.gold} />
        <Circle cx={298} cy={179} r={9} fill="none" stroke={C.gold} strokeWidth={0.8} opacity={0.4} />
      </G>

      {/* Back stacked index card peeking delicately behind central specimen plate */}
      <Rect
        x={126}
        y={60}
        width={126}
        height={138}
        rx={14}
        fill={C.navySoft}
        opacity={0.36}
        transform="rotate(4 189 129)"
      />
      <Rect
        x={108}
        y={62}
        width={126}
        height={138}
        rx={14}
        fill={C.blueGrey}
        opacity={0.14}
        transform="rotate(-4 171 131)"
      />

      {/* Central Warm Ivory specimen folio plate */}
      <Rect
        x={116}
        y={56}
        width={128}
        height={142}
        rx={14}
        fill={C.ivory}
        stroke={C.gold}
        strokeWidth={1}
        opacity={0.98}
      />

      {/* Typographic baseline / cap-height / x-height hairline rules inside specimen card */}
      {showSpecimenRules ? (
        <>
          <G stroke={C.greyDeep} strokeWidth={0.7} opacity={0.75}>
            <Line x1={132} y1={86} x2={228} y2={86} strokeDasharray="2 3" />
            <Line x1={132} y1={138} x2={228} y2={138} />
          </G>
          <Line x1={132} y1={151} x2={166} y2={151} stroke={C.gold} strokeWidth={2} strokeLinecap="round" />
          <Line x1={132} y1={164} x2={224} y2={164} stroke={C.greyDeep} strokeWidth={2.2} strokeLinecap="round" />
          <Line x1={132} y1={174} x2={208} y2={174} stroke={C.greyDeep} strokeWidth={2.2} strokeLinecap="round" opacity={0.75} />
          <Line x1={132} y1={184} x2={182} y2={184} stroke={C.navyMist} strokeWidth={1.8} strokeLinecap="round" opacity={0.5} />
        </>
      ) : (
        <>
          <Line x1={142} y1={166} x2={218} y2={166} stroke={C.greyDeep} strokeWidth={2} strokeLinecap="round" opacity={0.7} />
          <Line x1={158} y1={177} x2={202} y2={177} stroke={C.gold} strokeWidth={1.8} strokeLinecap="round" opacity={0.85} />
        </>
      )}

      {/* Quiet gold diamond accent above the specimen plate */}
      <Path d="M180 35 L184 39 L180 43 L176 39 Z" fill={C.gold} />
      <Line x1={144} y1={39} x2={170} y2={39} stroke={C.gold} strokeWidth={0.8} opacity={0.5} />
      <Line x1={190} y1={39} x2={216} y2={39} stroke={C.gold} strokeWidth={0.8} opacity={0.5} />

      {/* Subtle spaced-recall retention cadence along the bottom of the plate */}
      <G>
        <Line x1={52} y1={242} x2={308} y2={242} stroke={C.navyMist} strokeWidth={0.8} opacity={0.35} />
        <Rect x={74} y={232} width={22} height={10} rx={3} fill={C.navyMist} opacity={0.45} />
        <Rect x={118} y={226} width={22} height={16} rx={3} fill={C.navyMist} opacity={0.62} />
        <Rect x={162} y={219} width={22} height={23} rx={3} fill={C.blueGrey} opacity={0.72} />
        <Rect x={206} y={213} width={22} height={29} rx={3} fill={C.ivory} opacity={0.88} />
        <Rect x={250} y={208} width={26} height={34} rx={3} fill={C.gold} opacity={0.96} />
        <Circle cx={263} cy={200} r={2.5} fill={C.gold} />
      </G>
    </Svg>
  );
}
