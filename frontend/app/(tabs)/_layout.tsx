import React from 'react';
import { Platform, View } from 'react-native';
import { Tabs } from 'expo-router';
import { NativeTabs } from 'expo-router/unstable-native-tabs';
import { Icon } from '@/src/components/Icon';
import { fontFamily, useTheme } from '@/src/theme';
import { TABS, usesNativeTabs } from '@/src/navigation';
import { tapHaptic } from '@/src/utils/feedback';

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
      screenListeners={{
        tabPress: () => tapHaptic(),
      }}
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
          elevation: 0,
          shadowOpacity: 0,
          height: Platform.OS === 'web' ? 68 : 66,
          paddingTop: Platform.OS === 'web' ? 2 : 5,
        },
        tabBarItemStyle: { alignSelf: 'center', paddingTop: 2 },
        tabBarIconStyle: { width: 52, height: 32, marginBottom: 2 },
        tabBarLabelStyle: { fontFamily: fontFamily.semibold, fontSize: 11, marginTop: 1 },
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
              <View style={{ width: 52, height: 32, alignItems: 'center', justifyContent: 'center' }}>
                {focused ? (
                  <View
                    style={{
                      position: 'absolute',
                      top: -4,
                      width: 20,
                      height: 3,
                      borderRadius: 2,
                      backgroundColor: colors.accent,
                    }}
                  />
                ) : null}
                <View
                  style={{
                    width: 48,
                    height: 28,
                    alignItems: 'center',
                    justifyContent: 'center',
                    borderRadius: 14,
                    backgroundColor: focused ? colors.brandTertiary : 'transparent',
                  }}
                >
                  <Icon name={(focused ? t.icon : t.iconOutline) as any} size={22} color={color as string} />
                </View>
              </View>
            ),
          }}
        />
      ))}
    </Tabs>
  );
}
