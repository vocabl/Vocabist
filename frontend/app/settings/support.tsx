import React from 'react';
import { View, Pressable, Linking, Platform } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { BackHeader } from '@/src/components/BackHeader';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { legal } from '@/src/legal';

/**
 * Support & legal. Contact is shown only when the operator has set a support email
 * (EXPO_PUBLIC_SUPPORT_EMAIL); nothing is invented when it is missing.
 */
export default function SupportSettings() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  return (
    <Screen testID="settings-support-screen">
      <BackHeader title="Support & legal" testID="settings-support-title" />
      <View style={styles.list}>
        <LinkRow icon="shield-account-outline" label="Privacy policy" onPress={() => router.push('/legal/privacy' as Href)} testID="privacy-link" first />
        <LinkRow icon="file-document-outline" label="Terms of service" onPress={() => router.push('/legal/terms' as Href)} testID="terms-link" />
        {legal.supportEmail ? (
          <LinkRow icon="email-outline" label="Contact support" external
            onPress={() => Linking.openURL(`mailto:${legal.supportEmail}`)} testID="support-link" />
        ) : null}
      </View>
      {!legal.supportEmail ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }} testID="support-unavailable">
          A support contact hasn't been published yet.
        </AppText>
      ) : null}
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 20, textAlign: 'center' }}>
        Vocabist · {Platform.OS === 'web' ? 'web' : Platform.OS}
      </AppText>
    </Screen>
  );
}

function LinkRow({ icon, label, onPress, external, first, testID }: {
  icon: React.ComponentProps<typeof Icon>['name']; label: string; onPress: () => void;
  external?: boolean; first?: boolean; testID?: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable onPress={onPress} accessibilityRole={external ? 'link' : 'button'} testID={testID}
      style={({ pressed }) => [styles.row, !first && styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
      <Icon name={icon} size={20} color={colors.onSurfaceTertiary} />
      <AppText variant="body" style={{ flex: 1 }}>{label}</AppText>
      <Icon name={external ? 'open-in-new' : 'chevron-right'} size={18} color={colors.muted} />
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  list: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, overflow: 'hidden' },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 52 },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
