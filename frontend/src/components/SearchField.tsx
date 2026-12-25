import React, { forwardRef } from 'react';
import { View, TextInput, Pressable, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { Icon } from './Icon';

type Props = {
  value: string;
  onChangeText: (v: string) => void;
  onSubmit?: () => void;
  onClear?: () => void;
  onFocus?: () => void;
  onBlur?: () => void;
  placeholder?: string;
  accessibilityLabel?: string;
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

/** Plain search input: magnifier, text, clear button. Native keyboard search action. */
export const SearchField = forwardRef<TextInput, Props>(function SearchField(
  { value, onChangeText, onSubmit, onClear, onFocus, onBlur, placeholder = 'Search', accessibilityLabel, style, testID },
  ref,
) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <View style={[styles.bar, style]}>
      <Icon name="magnify" size={20} color={colors.muted} />
      <TextInput
        ref={ref}
        testID={testID}
        value={value}
        onChangeText={onChangeText}
        onSubmitEditing={onSubmit}
        onFocus={onFocus}
        onBlur={onBlur}
        placeholder={placeholder}
        placeholderTextColor={colors.muted}
        style={styles.input}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        clearButtonMode="never"
        accessibilityLabel={accessibilityLabel ?? placeholder}
        maxFontSizeMultiplier={1.4}
      />
      {value ? (
        <Pressable
          onPress={onClear ?? (() => onChangeText(''))}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Clear search"
          style={styles.clear}
          testID={testID ? `${testID}-clear` : undefined}
        >
          <Icon name="close-circle" size={18} color={colors.muted} />
        </Pressable>
      ) : null}
    </View>
  );
});

const useStyles = makeStyles((t) => ({
  bar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1,
    borderColor: t.colors.border,
    borderRadius: t.radius.md,
    paddingLeft: t.spacing.md,
    minHeight: 48,
    ...t.shadow.sm,
  },
  input: { flex: 1, fontFamily: t.fontFamily.regular, fontSize: 16, color: t.colors.onSurface, minHeight: 46, paddingVertical: 8 },
  clear: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
}));
