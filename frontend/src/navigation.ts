import { Platform } from 'react-native';
import type { Href } from 'expo-router';

// iOS 26+ gets native Liquid Glass tabs; everything else uses the classic JS bar.
export const usesNativeTabs =
  Platform.OS === 'ios' && parseInt(String(Platform.Version), 10) >= 26;

/**
 * The five student destinations, in tab-bar order. One icon family
 * (Material Design Icons: filled when active, outline when inactive) and the
 * matching SF Symbol for native iOS tabs.
 */
export const TABS = [
  { name: 'home', label: 'Home', icon: 'home-variant', iconOutline: 'home-variant-outline', sf: 'house.fill' },
  { name: 'raman', label: 'Raman', icon: 'robot-happy', iconOutline: 'robot-happy-outline', sf: 'bubble.left.and.bubble.right.fill' },
  { name: 'practice', label: 'Practice', icon: 'cards', iconOutline: 'cards-outline', sf: 'rectangle.stack.fill' },
  { name: 'saved', label: 'Saved', icon: 'bookmark', iconOutline: 'bookmark-outline', sf: 'bookmark.fill' },
  { name: 'profile', label: 'Profile', icon: 'account-circle', iconOutline: 'account-circle-outline', sf: 'person.crop.circle.fill' },
] as const;

export type TabName = (typeof TABS)[number]['name'];

export const tabHref = (name: TabName): Href => `/(tabs)/${name}` as Href;
