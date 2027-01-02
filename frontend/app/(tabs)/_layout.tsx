import React from 'react';
import { View } from 'react-native';
import { Tabs } from 'expo-router';
import { NativeTabs } from 'expo-router/unstable-native-tabs';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Icon } from '@/src/components/Icon';
import { fontFamily, useTheme } from '@/src/theme';
import { CENTER_TAB_INDEX, CENTER_TAB_NAME, HIDDEN_TABS, TABS, usesNativeTabs } from '@/src/navigation';
import { tapHaptic } from '@/src/utils/feedback';

const BAR = 56;
/** Raman's circular centre button. 56 >= the 44pt minimum touch target. */
const CENTER = 56;
/**
 * How far the centre button rises above the top edge of the bar. Deliberately small:
 * CENTER - CENTER_LIFT = 44dp of the button stays inside the bar, so a full 44pt touch
 * target is hit-testable even on Android, where anything drawn outside the parent's bounds
 * receives no touches. The bar itself never clips (overflow: 'visible'), so the overhang
 * is drawn, and on web and iOS it is tappable too.
 */
const CENTER_LIFT = 12;

/** Raman's raised, softly shadowed mascot button in the middle of the bar. */
function RamanCenterIcon({ focused }: { focused: boolean }) {
  const { colors, shadow } = useTheme();
  const tab = TABS[CENTER_TAB_INDEX];
  return (
    <View
      style={{
        width: CENTER,
        height: CENTER,
        borderRadius: CENTER / 2,
        marginTop: -CENTER_LIFT,
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: colors.brand,
        borderWidth: 3,
        borderColor: colors.surfaceSecondary,
        ...shadow.md,
      }}
    >
      <Icon name={(focused ? tab.icon : tab.iconOutline) as never} size={28} color={colors.onBrand} />
    </View>
  );
}

export default function TabsLayout() {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  if (usesNativeTabs) {
    // Native Liquid Glass tabs cannot host a custom raised button; they keep the
    // same five destinations in the same order with Raman's SF Symbol in the centre.
    return (
      <NativeTabs tintColor={colors.brand}>
        {TABS.map((t) => (
          <NativeTabs.Trigger key={t.name} name={t.name}>
            <NativeTabs.Trigger.Icon sf={t.sf as never} />
            <NativeTabs.Trigger.Label>{t.label}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        ))}
        {HIDDEN_TABS.map((t) => (
          <NativeTabs.Trigger key={t.name} name={t.name} hidden>
            <NativeTabs.Trigger.Label>{t.label}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        ))}
      </NativeTabs>
    );
  }

  return (
    <Tabs
      screenListeners={{
        tabPress: () => tapHaptic(),
      }}
      screenOptions={{
        headerShown: false,
        lazy: true,
        animation: 'none',
        tabBarActiveTintColor: colors.brand,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: {
          backgroundColor: colors.surfaceSecondary,
          borderTopColor: colors.divider,
          borderTopWidth: 1,
          elevation: 0,
          shadowOpacity: 0,
          // Safe areas: the bar grows by the system navigation inset and pads its content
          // away from it, so it never sits under the Android/iOS system navigation.
          height: BAR + insets.bottom,
          paddingTop: 4,
          paddingBottom: insets.bottom,
          // The raised Raman button leaves the bar's bounds; never clip it.
          overflow: 'visible',
        },
        tabBarItemStyle: { alignSelf: 'center', paddingTop: 2 },
        tabBarIconStyle: { width: 52, height: 28, marginBottom: 0 },
        tabBarLabelStyle: { fontFamily: fontFamily.semibold, fontSize: 11, marginTop: 0 },
        tabBarAllowFontScaling: false,
      }}
    >
      {TABS.map((t) => {
        const center = t.name === CENTER_TAB_NAME;
        return (
          <Tabs.Screen
            key={t.name}
            name={t.name}
            options={{
              title: t.label,
              tabBarAccessibilityLabel: t.label,
              tabBarButtonTestID: `tab-${t.name}`,
              // The mascot button carries the meaning; the screen reader still hears "Raman".
              ...(center
                ? {
                    tabBarLabel: () => null,
                    tabBarItemStyle: { alignSelf: 'center', paddingTop: 0 },
                    // The circle is CENTER tall but pulled up by CENTER_LIFT, so its laid-out
                    // box is CENTER - CENTER_LIFT and still fits the bar's content height.
                    tabBarIconStyle: { width: CENTER, height: CENTER - CENTER_LIFT, marginBottom: 0 },
                  }
                : null),
              tabBarIcon: center
                ? ({ focused }) => <RamanCenterIcon focused={focused} />
                : ({ focused, color }) => (
                    <View style={{ width: 48, height: 28, alignItems: 'center', justifyContent: 'center' }}>
                      <Icon name={(focused ? t.icon : t.iconOutline) as never} size={22} color={color as string} />
                    </View>
                  ),
            }}
          />
        );
      })}
      {/* Routable but not in the bar: Saved words now opens from Profile. */}
      {HIDDEN_TABS.map((t) => (
        <Tabs.Screen key={t.name} name={t.name} options={{ href: null, title: t.label }} />
      ))}
    </Tabs>
  );
}
