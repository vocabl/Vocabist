import React from 'react';
import { View } from 'react-native';
import { Tabs } from 'expo-router';
import { NativeTabs } from 'expo-router/unstable-native-tabs';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Icon } from '@/src/components/Icon';
import { fontFamily, useTheme } from '@/src/theme';
import { TABS, usesNativeTabs } from '@/src/navigation';
import { tapHaptic } from '@/src/utils/feedback';

const BAR = 56;

export default function TabsLayout() {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  if (usesNativeTabs) {
    return (
      <NativeTabs tintColor={colors.brand}>
        {TABS.map((t) => (
          <NativeTabs.Trigger key={t.name} name={t.name}>
            <NativeTabs.Trigger.Icon sf={t.sf as any} />
            <NativeTabs.Trigger.Label>{t.label}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        ))}
        <NativeTabs.Trigger name="discover" hidden>
          <NativeTabs.Trigger.Label>Discover</NativeTabs.Trigger.Label>
        </NativeTabs.Trigger>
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
          height: BAR + insets.bottom,
          paddingTop: 4,
          paddingBottom: insets.bottom,
        },
        tabBarItemStyle: { alignSelf: 'center', paddingTop: 2 },
        tabBarIconStyle: { width: 52, height: 28, marginBottom: 0 },
        tabBarLabelStyle: { fontFamily: fontFamily.semibold, fontSize: 11, marginTop: 0 },
        tabBarAllowFontScaling: false,
      }}
    >
      {TABS.map((t) => (
        <Tabs.Screen
          key={t.name}
          name={t.name}
          options={{
            title: t.label,
            tabBarAccessibilityLabel: t.label,
            tabBarButtonTestID: `tab-${t.name}`,
            tabBarIcon: ({ focused, color }) => (
              <View style={{ width: 48, height: 28, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name={(focused ? t.icon : t.iconOutline) as any} size={22} color={color as string} />
              </View>
            ),
          }}
        />
      ))}
      <Tabs.Screen name="discover" options={{ href: null, title: 'Discover' }} />
    </Tabs>
  );
}
