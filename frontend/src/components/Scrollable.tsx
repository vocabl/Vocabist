/**
 * The app's scrollables: drop-in replacements for React Native's ScrollView, FlatList and
 * SectionList and for react-native-keyboard-controller's KeyboardAwareScrollView, with the
 * same names and props. Every screen imports these (tests/scroll-reset.test.mjs fails when a
 * screen imports the originals), so every screen, tab, modal and nested scrollable starts at
 * the top whenever it is entered or re-entered. The rules are in src/utils/scrollReset.ts.
 *
 * Extra props:
 *   resetKey      reset when this value changes on the same screen (the next step or question,
 *                 another filter); never on the first render
 *   resetOnFocus  false for a scrollable that must keep its offset across navigation (only the
 *                 article reader, app/read/[id].tsx, which restores its own position); default true
 */
import React from 'react';
import {
  FlatList as RNFlatList,
  ScrollView as RNScrollView,
  SectionList as RNSectionList,
  type FlatListProps,
  type ScrollViewProps,
  type SectionListProps,
} from 'react-native';
import { KeyboardAwareScrollView as RNKeyboardAwareScrollView } from 'react-native-keyboard-controller';
import { useNavigation } from 'expo-router';
import { attachScrollReset, keyChanged, scrollToStart, type NavLike } from '@/src/utils/scrollReset';

type ResetProps = { resetKey?: unknown; resetOnFocus?: boolean };

/** The ref for the wrapped scrollable; owns the navigation subscription. Refs are read only in
 *  effects and event callbacks, never during render. */
function useScrollReset<T>(forwarded: React.ForwardedRef<T>, { resetKey, resetOnFocus = true }: ResetProps) {
  const node = React.useRef<T | null>(null);
  const navigation = useNavigation() as unknown as NavLike;
  React.useImperativeHandle(forwarded, () => node.current as T, []);

  // One subscription per mounted scrollable and screen; removed on unmount.
  React.useEffect(() => {
    if (!resetOnFocus) return undefined;
    return attachScrollReset(navigation, () => node.current);
  }, [navigation, resetOnFocus]);

  // Content replaced on the same screen: reset when the key changes, not on the first render.
  const lastKey = React.useRef<{ value: unknown } | null>(null);
  React.useEffect(() => {
    const previous = lastKey.current;
    lastKey.current = { value: resetKey };
    if (keyChanged(previous, resetKey)) scrollToStart(node.current, false);
  }, [resetKey]);

  return node;
}

export const ScrollView = React.forwardRef<RNScrollView, ScrollViewProps & ResetProps>(
  function ScrollView({ resetKey, resetOnFocus, ...props }, ref) {
    const scrollRef = useScrollReset(ref, { resetKey, resetOnFocus });
    return <RNScrollView ref={scrollRef} {...props} />;
  },
);

function FlatListInner<T>(
  { resetKey, resetOnFocus, ...props }: FlatListProps<T> & ResetProps,
  ref: React.ForwardedRef<RNFlatList<T>>,
) {
  const scrollRef = useScrollReset(ref, { resetKey, resetOnFocus });
  return <RNFlatList ref={scrollRef} {...props} />;
}
export const FlatList = React.forwardRef(FlatListInner) as <T>(
  props: FlatListProps<T> & ResetProps & { ref?: React.Ref<RNFlatList<T>> },
) => React.ReactElement | null;

function SectionListInner<T, S>(
  { resetKey, resetOnFocus, ...props }: SectionListProps<T, S> & ResetProps,
  ref: React.ForwardedRef<RNSectionList<T, S>>,
) {
  const scrollRef = useScrollReset(ref, { resetKey, resetOnFocus });
  return <RNSectionList ref={scrollRef} {...props} />;
}
export const SectionList = React.forwardRef(SectionListInner) as <T, S = object>(
  props: SectionListProps<T, S> & ResetProps & { ref?: React.Ref<RNSectionList<T, S>> },
) => React.ReactElement | null;

type KeyboardAwareProps = React.ComponentPropsWithoutRef<typeof RNKeyboardAwareScrollView>;
type KeyboardAwareRef = React.ComponentRef<typeof RNKeyboardAwareScrollView>;
export const KeyboardAwareScrollView = React.forwardRef<KeyboardAwareRef, KeyboardAwareProps & ResetProps>(
  function KeyboardAwareScrollView({ resetKey, resetOnFocus, ...props }, ref) {
    const scrollRef = useScrollReset(ref, { resetKey, resetOnFocus });
    return <RNKeyboardAwareScrollView ref={scrollRef} {...props} />;
  },
);
