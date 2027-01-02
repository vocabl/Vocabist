import { Platform } from 'react-native';
import type { Href } from 'expo-router';

// iOS 26+ gets native Liquid Glass tabs; everything else uses the classic JS bar.
export const usesNativeTabs =
  Platform.OS === 'ios' && parseInt(String(Platform.Version), 10) >= 26;

/**
 * The five student destinations, in tab-bar order: Home | Discover | Raman | Practice | Profile.
 * Raman sits in the centre and gets the raised mascot treatment (app/(tabs)/_layout.tsx).
 * One icon family (Material Design Icons: filled when active, outline when inactive) and the
 * matching SF Symbol for native iOS tabs.
 */
export const TABS = [
  { name: 'home', label: 'Home', icon: 'home-variant', iconOutline: 'home-variant-outline', sf: 'house.fill' },
  { name: 'discover', label: 'Discover', icon: 'compass', iconOutline: 'compass-outline', sf: 'safari.fill' },
  { name: 'raman', label: 'Raman', icon: 'robot-happy', iconOutline: 'robot-happy-outline', sf: 'bubble.left.and.bubble.right.fill' },
  { name: 'practice', label: 'Practice', icon: 'cards', iconOutline: 'cards-outline', sf: 'rectangle.stack.fill' },
  { name: 'profile', label: 'Profile', icon: 'account-circle', iconOutline: 'account-circle-outline', sf: 'person.crop.circle.fill' },
] as const;

/** Index of the centre tab. Raman must stay in the middle of the five. */
export const CENTER_TAB_INDEX = 2;

/** The centre tab, asserted at build time to be Raman. */
export const CENTER_TAB_NAME: 'raman' = TABS[CENTER_TAB_INDEX].name;

/**
 * Routes that live in app/(tabs)/ but are not shown in the tab bar. They stay
 * navigable (tabHref('saved') and every existing '/(tabs)/saved' link keep working);
 * the layout registers them with `href: null` / a hidden NativeTabs trigger.
 * Saved Words moved into Profile — see app/(tabs)/profile.tsx.
 */
export const HIDDEN_TABS = [
  { name: 'saved', label: 'Saved words' },
] as const;

export type VisibleTabName = (typeof TABS)[number]['name'];
export type HiddenTabName = (typeof HIDDEN_TABS)[number]['name'];

/** Every route under app/(tabs)/, whether or not it has a tab-bar button. */
export type TabName = VisibleTabName | HiddenTabName;

export const tabHref = (name: TabName): Href => `/(tabs)/${name}` as Href;
