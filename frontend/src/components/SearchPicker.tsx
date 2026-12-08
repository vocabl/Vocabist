import React, { useMemo, useState } from 'react';
import { Modal, Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';
import { Input } from './Input';
import { SectionList } from '@/src/components/Scrollable';

export type PickerItem = { key: string; label: string; sublabel?: string; leading?: string };
export type PickerSection = { title: string; data: PickerItem[] };

type Props = {
  visible: boolean;
  title: string;
  placeholder: string;
  emptyText: string;
  /** Sections for an empty query and for a search (parent decides the matching rules). */
  sectionsFor: (query: string) => PickerSection[];
  selectedKey?: string | null;
  onSelect: (key: string) => void;
  onClose: () => void;
  closeLabel: string;
  testID?: string;
};

/** Full-screen searchable list (countries, time zones, languages). */
export function SearchPicker({
  visible, title, placeholder, emptyText, sectionsFor, selectedKey, onSelect, onClose, closeLabel, testID,
}: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const [query, setQuery] = useState('');
  const sections = useMemo(() => sectionsFor(query).filter((s) => s.data.length), [sectionsFor, query]);

  return (
    <Modal visible={visible} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={[styles.container, { paddingTop: insets.top + 8 }]} testID={testID}>
        <View style={styles.header}>
          <AppText variant="heading" accessibilityRole="header" style={{ flex: 1 }} numberOfLines={2}>{title}</AppText>
          <Pressable onPress={onClose} hitSlop={10} accessibilityRole="button" accessibilityLabel={closeLabel} testID={`${testID}-close`}>
            <Icon name="close" size={26} color={colors.onSurface} />
          </Pressable>
        </View>
        <View style={styles.search}>
          <Input
            testID={`${testID}-search`}
            icon="magnify"
            placeholder={placeholder}
            autoCorrect={false}
            autoCapitalize="none"
            value={query}
            onChangeText={setQuery}
            accessibilityLabel={placeholder}
          />
        </View>
        <SectionList
          sections={sections}
          keyExtractor={(item, i) => `${item.key}-${i}`}
          keyboardShouldPersistTaps="handled"
          stickySectionHeadersEnabled={false}
          contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}
          renderSectionHeader={({ section }) => (
            section.title ? <AppText variant="overline" color={colors.muted} style={styles.sectionTitle}>{section.title}</AppText> : null
          )}
          ListEmptyComponent={<AppText color={colors.muted} style={styles.empty}>{emptyText}</AppText>}
          renderItem={({ item }) => {
            const selected = item.key === selectedKey;
            return (
              <Pressable
                onPress={() => { onSelect(item.key); setQuery(''); }}
                style={({ pressed }) => [styles.row, pressed && { backgroundColor: colors.surfaceTertiary }]}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                accessibilityLabel={item.sublabel ? `${item.label}, ${item.sublabel}` : item.label}
                testID={`${testID}-item-${item.key}`}
              >
                {item.leading ? <AppText size={22} style={styles.leading}>{item.leading}</AppText> : null}
                <View style={{ flex: 1 }}>
                  <AppText variant="body" color={colors.onSurface}>{item.label}</AppText>
                  {item.sublabel ? <AppText variant="caption" color={colors.muted}>{item.sublabel}</AppText> : null}
                </View>
                {selected ? <Icon name="check" size={22} color={colors.brand} /> : null}
              </Pressable>
            );
          }}
        />
      </View>
    </Modal>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.xl, marginBottom: t.spacing.md },
  search: { paddingHorizontal: t.spacing.xl, marginBottom: t.spacing.sm },
  sectionTitle: { paddingHorizontal: t.spacing.xl, marginTop: t.spacing.lg, marginBottom: t.spacing.xs },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.xl, paddingVertical: 12, minHeight: 52 },
  leading: { width: 30, textAlign: 'center' },
  empty: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.xl },
}));
