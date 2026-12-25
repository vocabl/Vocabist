import React from 'react';
import { Platform } from 'react-native';
import { Tabs } from 'expo-router';
import { NativeTabs } from 'expo-router/unstable-native-tabs';
import { Icon } from '@/src/components/Icon';
import { fontFamily, useTheme } from '@/src/theme';
import { TABS, usesNativeTabs } from '@/src/navigation';

export default function TabsLayout() {
  const { colors } = useTheme();
  if (usesNativeTabs) {
    return (
      <NativeTabs tintColor={colors.brand}>
        {TABS.map((t) => (
          <NativeTabs.Trigger key={t.name} name={t.name}>
            <NativeTabs.Trigger.Icon sf={t.sf as any} />
            <NativeTabs.Trigger.Label>{t.label}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        ))}
      </NativeTabs>
    );
  }

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        // Tabs stay mounted after first visit, so filters and loaded data survive switching; the
        // scroll position does not: every tab starts at the top (src/components/Scrollable.tsx).
        lazy: true,
        animation: 'none',
        tabBarActiveTintColor: colors.brand,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: {
          backgroundColor: colors.surfaceSecondary,
          borderTopColor: colors.divider,
          borderTopWidth: 1,
          elevation: 2,
          shadowColor: '#1A1A18',
          shadowOffset: { width: 0, height: -2 },
          shadowOpacity: 0.04,
          shadowRadius: 8,
          ...(Platform.OS === 'web' ? { height: 64 } : {}),
        },
        tabBarItemStyle: { alignSelf: 'center', paddingTop: 3 },
        tabBarLabelStyle: { fontFamily: fontFamily.medium, fontSize: 11 },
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
              <Icon name={(focused ? t.icon : t.iconOutline) as any} size={24} color={color as string} />
            ),
          }}
        />
      ))}
    </Tabs>
  );
}
