import React, { useEffect } from 'react';
import { Platform, Pressable, View, type StyleProp, type ViewStyle } from 'react-native';
import Svg, { Circle, Ellipse, G, Line, Path, Rect } from 'react-native-svg';
import Animated, {
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import * as Haptics from 'expo-haptics';
import { useTheme } from '@/src/theme';

export type RamanMascotState =
  | 'idle'
  | 'greeting'
  | 'thinking'
  | 'explaining'
  | 'correct'
  | 'incorrect'
  | 'achievement';

export const RAMAN_MASCOT_STATES: readonly RamanMascotState[] = [
  'idle',
  'greeting',
  'thinking',
  'explaining',
  'correct',
  'incorrect',
  'achievement',
] as const;

export const RAMAN_STATE_LABELS: Record<RamanMascotState, string> = {
  idle: 'Raman is ready to help',
  greeting: 'Raman says hello',
  thinking: 'Raman is thinking',
  explaining: 'Raman is explaining',
  correct: 'Raman celebrates your correct answer',
  incorrect: 'Raman encourages you to try again',
  achievement: 'Raman celebrates your achievement',
};

type Props = {
  state?: RamanMascotState;
  /** Square bounding size in dp (default 56). Keep compact inside headers/banners. */
  size?: number;
  /** Optional press handler; mascot always performs a playful tactile bounce when interactive. */
  onPress?: () => void;
  /** Explicit accessibility label override. */
  accessibilityLabel?: string;
  testID?: string;
  style?: StyleProp<ViewStyle>;
};

const SPRING = { damping: 14, stiffness: 260, mass: 0.65 };

/**
 * Interactive vector mascot for Raman — built with react-native-svg and
 * react-native-reanimated (zero extra dependencies, reduced-motion safe).
 * Palette matches the approved Playful Intelligence identity in both light and dark modes.
 */
export function RamanMascot({
  state = 'idle',
  size = 56,
  onPress,
  accessibilityLabel,
  testID = 'raman-mascot',
  style,
}: Props) {
  const { scheme } = useTheme();
  const isDark = scheme === 'dark';
  const reducedMotion = useReducedMotion();

  // Brand palette tuned for crisp figure-ground contrast in both light and dark modes.
  const pal = isDark
    ? {
        shell: '#147F82',
        shellDark: '#0C5255',
        shellHighlight: '#28A6A9',
        visor: '#0A1922',
        visorRim: '#2E6C73',
        eye: '#66E8E2',
        eyeGlow: 'rgba(102,232,226,0.22)',
        coral: '#FF7D4D',
        coralSoft: 'rgba(255,125,77,0.34)',
        gold: '#F7C658',
        mint: '#5CE6A0',
        shadow: 'rgba(0,0,0,0.4)',
        halo: 'rgba(40,166,169,0.20)',
        mouth: '#78F0EA',
        amber: '#F6B954',
      }
    : {
        shell: '#0E6B6E',
        shellDark: '#0A4D50',
        shellHighlight: '#209094',
        visor: '#112530',
        visorRim: '#3A7F84',
        eye: '#62E5DF',
        eyeGlow: 'rgba(98,229,223,0.24)',
        coral: '#FF6B35',
        coralSoft: 'rgba(255,107,53,0.30)',
        gold: '#F4B942',
        mint: '#38C882',
        shadow: 'rgba(14,107,110,0.18)',
        halo: 'rgba(14,107,110,0.10)',
        mouth: '#7AF0EA',
        amber: '#E09124',
      };

  const bobY = useSharedValue(0);
  const tilt = useSharedValue(0);
  const tapScale = useSharedValue(1);

  useEffect(() => {
    if (reducedMotion) {
      bobY.value = 0;
      tilt.value = 0;
      return;
    }
    if (state === 'correct' || state === 'achievement') {
      bobY.value = withRepeat(
        withSequence(
          withTiming(-5, { duration: 240, easing: Easing.out(Easing.quad) }),
          withTiming(0, { duration: 280, easing: Easing.in(Easing.quad) }),
        ),
        3,
        false,
      );
      tilt.value = withSequence(
        withTiming(-5, { duration: 180 }),
        withTiming(5, { duration: 180 }),
        withTiming(0, { duration: 200 }),
      );
    } else if (state === 'thinking') {
      bobY.value = withRepeat(
        withSequence(
          withTiming(-2, { duration: 900, easing: Easing.inOut(Easing.sin) }),
          withTiming(1, { duration: 900, easing: Easing.inOut(Easing.sin) }),
        ),
        -1,
        true,
      );
      tilt.value = withTiming(-6, { duration: 320 });
    } else if (state === 'greeting') {
      bobY.value = withRepeat(
        withSequence(
          withTiming(-3, { duration: 380, easing: Easing.inOut(Easing.sin) }),
          withTiming(0, { duration: 380, easing: Easing.inOut(Easing.sin) }),
        ),
        2,
        false,
      );
      tilt.value = withSequence(
        withTiming(4, { duration: 200 }),
        withTiming(-3, { duration: 220 }),
        withTiming(0, { duration: 220 }),
      );
    } else if (state === 'incorrect') {
      bobY.value = withTiming(0, { duration: 200 });
      tilt.value = withSequence(
        withTiming(-4, { duration: 140 }),
        withTiming(4, { duration: 140 }),
        withTiming(-2, { duration: 140 }),
        withTiming(0, { duration: 160 }),
      );
    } else if (state === 'explaining') {
      bobY.value = withRepeat(
        withSequence(
          withTiming(-2.2, { duration: 600, easing: Easing.inOut(Easing.sin) }),
          withTiming(0.8, { duration: 600, easing: Easing.inOut(Easing.sin) }),
        ),
        -1,
        true,
      );
      tilt.value = withTiming(2, { duration: 280 });
    } else {
      // Calm idle hover
      bobY.value = withRepeat(
        withSequence(
          withTiming(-2, { duration: 1600, easing: Easing.inOut(Easing.sin) }),
          withTiming(1.5, { duration: 1600, easing: Easing.inOut(Easing.sin) }),
        ),
        -1,
        true,
      );
      tilt.value = withTiming(0, { duration: 300 });
    }
  }, [state, reducedMotion, bobY, tilt]);

  const animStyle = useAnimatedStyle(() => ({
    transform: [
      { translateY: bobY.value },
      { rotate: `${tilt.value}deg` },
      { scale: tapScale.value },
    ],
  }));

  const handlePress = () => {
    if (!reducedMotion) {
      tapScale.set(
        withSequence(
          withSpring(0.9, SPRING),
          withSpring(1.07, SPRING),
          withSpring(1, SPRING),
        ),
      );
    }
    if (Platform.OS !== 'web') {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    }
    onPress?.();
  };

  const label = accessibilityLabel ?? RAMAN_STATE_LABELS[state];
  const accentColor =
    state === 'correct' || state === 'achievement'
      ? pal.gold
      : state === 'incorrect'
        ? pal.amber
        : pal.coral;

  const svg = (
    <Animated.View style={[{ width: size, height: size }, animStyle]}>
      <Svg width={size} height={size} viewBox="0 0 100 100">
        {/* Soft ambient halo */}
        <Circle cx={50} cy={52} r={44} fill={pal.halo} />

        {/* Ground shadow */}
        <Ellipse cx={50} cy={92} rx={22} ry={4.5} fill={pal.shadow} />

        {/* Celebratory & state-specific overhead glyphs */}
        {state === 'achievement' ? (
          <G>
            {/* Floating gold crown star */}
            <Path
              d="M50 3 L53.2 10.2 L61 11 L55.2 16.3 L56.8 24 L50 20 L43.2 24 L44.8 16.3 L39 11 L46.8 10.2 Z"
              fill={pal.gold}
            />
            <Circle cx={20} cy={22} r={3.2} fill={pal.coral} />
            <Circle cx={82} cy={20} r={3.0} fill={pal.mint} />
            <Circle cx={16} cy={40} r={2.2} fill={pal.gold} />
            <Circle cx={85} cy={38} r={2.2} fill={pal.coral} />
          </G>
        ) : state === 'correct' ? (
          <G>
            <Path d="M22 18 L24 23 L29 25 L24 27 L22 32 L20 27 L15 25 L20 23 Z" fill={pal.gold} />
            <Path d="M80 17 L81.8 21.2 L86 23 L81.8 24.8 L80 29 L78.2 24.8 L74 23 L78.2 21.2 Z" fill={pal.mint} />
            <Circle cx={72} cy={13} r={2.3} fill={pal.coral} />
            <Circle cx={28} cy={12} r={2} fill={pal.mint} />
          </G>
        ) : state === 'thinking' ? (
          <G>
            <Circle cx={74} cy={21} r={2.6} fill={pal.gold} opacity={0.75} />
            <Circle cx={81} cy={14} r={3.8} fill={pal.gold} opacity={0.92} />
            <Circle cx={89} cy={9} r={2.2} fill={pal.coral} opacity={0.85} />
          </G>
        ) : state === 'greeting' ? (
          <G>
            <Path d="M77 21 L79 25 L83 27 L79 29 L77 33 L75 29 L71 27 L75 25 Z" fill={pal.gold} />
            <Circle cx={20} cy={27} r={2.5} fill={pal.coral} opacity={0.9} />
          </G>
        ) : null}

        {/* Antenna (hidden beneath crown star in achievement mode for clean silhouette) */}
        {state !== 'achievement' ? (
          <G>
            <Line x1={50} y1={26} x2={50} y2={15} stroke={pal.shellDark} strokeWidth={3.5} strokeLinecap="round" />
            <Circle cx={50} cy={12} r={6} fill={accentColor} />
            <Circle cx={48.2} cy={10.2} r={1.8} fill="#FFFFFF" opacity={0.7} />
          </G>
        ) : null}

        {/* Side ear pods */}
        <Rect x={14} y={40} width={8} height={16} rx={4} fill={pal.coral} />
        <Rect x={78} y={40} width={8} height={16} rx={4} fill={pal.coral} />

        {/* Left arm */}
        {state === 'greeting' ? (
          <Path d="M26 67 Q14 55 15 41" stroke={pal.shellDark} strokeWidth={6} strokeLinecap="round" fill="none" />
        ) : (
          <Path d="M28 69 Q19 72 20 80" stroke={pal.shellDark} strokeWidth={5.5} strokeLinecap="round" fill="none" />
        )}
        {state === 'greeting' ? <Circle cx={15} cy={39} r={4.2} fill={pal.gold} /> : null}

        {/* Right arm */}
        {state === 'explaining' ? (
          <Path d="M72 67 Q84 60 85 50" stroke={pal.shellDark} strokeWidth={6} strokeLinecap="round" fill="none" />
        ) : state === 'correct' || state === 'achievement' ? (
          <Path d="M72 66 Q84 54 83 41" stroke={pal.shellDark} strokeWidth={6} strokeLinecap="round" fill="none" />
        ) : (
          <Path d="M72 69 Q81 72 80 80" stroke={pal.shellDark} strokeWidth={5.5} strokeLinecap="round" fill="none" />
        )}
        {state === 'explaining' || state === 'correct' || state === 'achievement' ? (
          <Circle cx={state === 'explaining' ? 85 : 83} cy={state === 'explaining' ? 48 : 39} r={4.2} fill={pal.gold} />
        ) : null}

        {/* Torso */}
        <Rect x={28} y={64} width={44} height={22} rx={10} fill={pal.shellDark} />
        <Rect x={30} y={65} width={40} height={18} rx={9} fill={pal.shell} />
        {/* Chest emblem (gold badge / mint check) */}
        <Circle cx={50} cy={74} r={5.8} fill={state === 'correct' ? pal.mint : pal.gold} />
        {state === 'correct' ? (
          <Path d="M47 74 L49.2 76.2 L53.2 71.8" stroke="#0C2419" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" fill="none" />
        ) : (
          <Circle cx={50} cy={74} r={2.2} fill={pal.shellDark} />
        )}

        {/* Head shell */}
        <Rect x={20} y={25} width={60} height={42} rx={18} fill={pal.shellDark} />
        <Rect x={21.5} y={26} width={57} height={38} rx={17} fill={pal.shell} />
        {/* Top glossy rim highlight */}
        <Path d="M31 31 Q50 26 69 31" stroke={pal.shellHighlight} strokeWidth={3.2} strokeLinecap="round" fill="none" opacity={0.85} />

        {/* Visor faceplate */}
        <Rect x={26} y={33} width={48} height={25} rx={12} fill={pal.visor} stroke={pal.visorRim} strokeWidth={1.6} />

        {/* Cheek accents */}
        <Ellipse cx={33} cy={50} rx={3.6} ry={2.1} fill={pal.coralSoft} />
        <Ellipse cx={67} cy={50} rx={3.6} ry={2.1} fill={pal.coralSoft} />

        {/* Eyes + mouth per state */}
        {state === 'correct' || state === 'achievement' || state === 'greeting' ? (
          <G>
            {/* Happy curved arcs */}
            <Path d="M35 45 Q40 39 45 45" stroke={pal.eye} strokeWidth={3.4} strokeLinecap="round" fill="none" />
            <Path d="M55 45 Q60 39 65 45" stroke={pal.eye} strokeWidth={3.4} strokeLinecap="round" fill="none" />
            {/* Cheerful smile */}
            <Path d="M43 51 Q50 56.5 57 51" stroke={pal.mouth} strokeWidth={2.4} strokeLinecap="round" fill="none" />
          </G>
        ) : state === 'thinking' ? (
          <G>
            {/* Upward-looking thoughtful eyes */}
            <Circle cx={40} cy={41.5} r={5.4} fill={pal.eyeGlow} />
            <Circle cx={60} cy={41.5} r={5.4} fill={pal.eyeGlow} />
            <Circle cx={41.5} cy={40.5} r={3.4} fill={pal.eye} />
            <Circle cx={61.5} cy={40.5} r={3.4} fill={pal.eye} />
            {/* Small thoughtful dot mouth */}
            <Line x1={46} y1={52} x2={54} y2={51} stroke={pal.gold} strokeWidth={2.3} strokeLinecap="round" />
          </G>
        ) : state === 'incorrect' ? (
          <G>
            {/* Gentle empathetic brows (raised inward = caring/curious, never angry) + soft warm mouth */}
            <Path d="M34.5 41.5 L42.5 39" stroke={pal.amber} strokeWidth={2.1} strokeLinecap="round" />
            <Path d="M65.5 41.5 L57.5 39" stroke={pal.amber} strokeWidth={2.1} strokeLinecap="round" />
            <Circle cx={40} cy={45} r={5.2} fill={pal.eyeGlow} />
            <Circle cx={60} cy={45} r={5.2} fill={pal.eyeGlow} />
            <Circle cx={40} cy={45} r={3.3} fill={pal.eye} />
            <Circle cx={60} cy={45} r={3.3} fill={pal.eye} />
            <Circle cx={41.1} cy={43.8} r={1.1} fill="#FFFFFF" />
            <Circle cx={61.1} cy={43.8} r={1.1} fill="#FFFFFF" />
            <Path d="M44.5 52 Q50 53.8 55.5 52" stroke={pal.amber} strokeWidth={2.2} strokeLinecap="round" fill="none" />
          </G>
        ) : state === 'explaining' ? (
          <G>
            {/* Engaged open eyes with sparkle */}
            <Circle cx={40} cy={43} r={5.6} fill={pal.eyeGlow} />
            <Circle cx={60} cy={43} r={5.6} fill={pal.eyeGlow} />
            <Circle cx={40} cy={43} r={3.8} fill={pal.eye} />
            <Circle cx={60} cy={43} r={3.8} fill={pal.eye} />
            <Circle cx={41.3} cy={41.6} r={1.3} fill="#FFFFFF" />
            <Circle cx={61.3} cy={41.6} r={1.3} fill="#FFFFFF" />
            {/* Open speaking mouth oval */}
            <Ellipse cx={50} cy={52.2} rx={4.2} ry={2.4} fill={pal.mouth} />
          </G>
        ) : (
          <G>
            {/* Calm idle intelligent eyes */}
            <Circle cx={40} cy={43.5} r={5.5} fill={pal.eyeGlow} />
            <Circle cx={60} cy={43.5} r={5.5} fill={pal.eyeGlow} />
            <Circle cx={40} cy={43.5} r={3.7} fill={pal.eye} />
            <Circle cx={60} cy={43.5} r={3.7} fill={pal.eye} />
            <Circle cx={41.2} cy={42.2} r={1.2} fill="#FFFFFF" />
            <Circle cx={61.2} cy={42.2} r={1.2} fill="#FFFFFF" />
            <Path d="M45 51.5 Q50 54.5 55 51.5" stroke={pal.mouth} strokeWidth={2.1} strokeLinecap="round" fill="none" />
          </G>
        )}
      </Svg>
    </Animated.View>
  );

  if (onPress) {
    return (
      <Pressable
        onPress={handlePress}
        accessibilityRole="button"
        accessibilityLabel={label}
        testID={testID}
        hitSlop={6}
        style={[{ alignItems: 'center', justifyContent: 'center' }, style]}
      >
        {svg}
      </Pressable>
    );
  }

  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={label}
      testID={testID}
      style={[{ alignItems: 'center', justifyContent: 'center' }, style]}
    >
      {svg}
    </View>
  );
}
