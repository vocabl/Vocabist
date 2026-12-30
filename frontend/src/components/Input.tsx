import React, { useState } from 'react';
import { View, TextInput, TextInputProps, Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';

type Props = TextInputProps & {
  label?: string;
  helperText?: string;
  icon?: React.ComponentProps<typeof Icon>['name'];
  error?: string;
  isPassword?: boolean;
  ref?: React.Ref<TextInput>;
};

export function Input({ label, helperText, icon, error, isPassword, style, ref, ...rest }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [focused, setFocused] = useState(false);
  const [hidden, setHidden] = useState(!!isPassword);

  const iconColor = error ? colors.error : focused ? colors.brand : colors.muted;

  return (
    <View style={styles.wrap}>
      {label ? (
        <AppText size={13} weight="medium" color={colors.onSurfaceTertiary} style={styles.label}>
          {label}
        </AppText>
      ) : null}
      <View style={[styles.field, focused && styles.focused, !!error && styles.errored]}>
        {icon ? <Icon name={icon} size={20} color={iconColor} /> : null}
        <TextInput
          ref={ref}
          {...rest}
          secureTextEntry={hidden}
          accessibilityLabel={rest.accessibilityLabel ?? label}
          onFocus={(e) => { setFocused(true); rest.onFocus?.(e); }}
          onBlur={(e) => { setFocused(false); rest.onBlur?.(e); }}
          placeholderTextColor={colors.muted}
          style={[styles.input, style]}
        />
        {isPassword ? (
          <Pressable
            onPress={() => setHidden((h) => !h)}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel={hidden ? 'Show password' : 'Hide password'}
            style={({ pressed }) => [styles.eyeBtn, pressed && { opacity: 0.65 }]}
          >
            <Icon name={hidden ? 'eye-outline' : 'eye-off-outline'} size={20} color={colors.muted} />
          </Pressable>
        ) : null}
      </View>
      {error ? (
        <View style={styles.errorRow} accessibilityLiveRegion="polite">
          <Icon name="alert-circle-outline" size={14} color={colors.error} />
          <AppText size={12.5} color={colors.error} style={{ flex: 1 }}>{error}</AppText>
        </View>
      ) : helperText ? (
        <AppText size={12.5} color={colors.muted} style={styles.helper}>{helperText}</AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { gap: 6 },
  label: { marginLeft: 2 },
  field: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.sm,
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderColor: 'transparent',
    paddingHorizontal: t.spacing.lg,
    height: 56,
  },
  focused: { borderColor: t.colors.brand, borderWidth: 2, backgroundColor: t.colors.surfaceSecondary },
  errored: { borderColor: t.colors.error, borderWidth: 2, backgroundColor: t.colors.errorSoft },
  input: {
    flex: 1,
    fontFamily: t.fontFamily.regular,
    fontSize: 16,
    color: t.colors.onSurface,
    height: '100%',
  },
  eyeBtn: {
    minWidth: 44,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: -10,
  },
  errorRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    marginLeft: 2,
  },
  helper: { marginLeft: 2 },
}));
