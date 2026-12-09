import React, { useEffect, useRef, useState } from 'react';
import { View, Linking, ActivityIndicator } from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import { useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { BackHeader } from '@/src/components/BackHeader';
import { Button } from '@/src/components/Button';
import { Screen } from '@/src/components/Screen';
import { useToast } from '@/src/components/Toast';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import { avatarKey } from '@/src/hooks/useAvatarSource';
import {
  AVATAR_PX, JPEG_QUALITIES, MAX_UPLOAD_BYTES, avatarKind, base64Bytes, canRetryUpload, centerSquare, photoError,
  pickProblem, type UploadState,
} from '@/src/utils/avatar';

type Prepared = { dataUrl: string; bytes: number };
type SaveResponse = { version: string };

/**
 * Profile photo: choose from the library or take one with the camera, crop it to a square in
 * the system editor, check the preview, then save. The photo is resized to 512 px and
 * compressed on the phone before upload; the server stores it for this account only and
 * serves it only to the signed-in owner. Replace or remove it at any time; without a photo
 * the initials are shown.
 */
export default function PhotoSettings() {
  const styles = useStyles();
  const { colors } = useTheme();
  const qc = useQueryClient();
  const toast = useToast();
  const { user, refresh } = useAuth();
  const [state, setState] = useState<UploadState>('idle');
  const [prepared, setPrepared] = useState<Prepared | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retryable, setRetryable] = useState(false);
  const [denied, setDenied] = useState<'camera' | 'library' | null>(null);
  const job = useRef(0);                        // a Cancel or a new pick makes older work stale
  const abort = useRef<AbortController | null>(null);
  const hasPhoto = avatarKind(user?.picture) !== 'none';

  useEffect(() => () => { abort.current?.abort(); }, []);

  const prepare = async (uri: string, width: number, height: number, id: number): Promise<Prepared | null> => {
    // square (the editor usually did this already), 512 px, JPEG; lower the quality if needed
    for (const q of JPEG_QUALITIES) {
      let ctx = ImageManipulator.manipulate(uri);
      if (width && height && width !== height) ctx = ctx.crop(centerSquare(width, height));
      ctx = ctx.resize({ width: AVATAR_PX, height: AVATAR_PX });
      const img = await ctx.renderAsync();
      const out = await img.saveAsync({ base64: true, compress: q, format: SaveFormat.JPEG });
      if (id !== job.current) return null;
      const b64 = out.base64 ?? '';
      const bytes = base64Bytes(b64);
      if (b64 && bytes <= MAX_UPLOAD_BYTES) return { dataUrl: `data:image/jpeg;base64,${b64}`, bytes };
    }
    throw new Error('too large');
  };

  const pick = async (source: 'camera' | 'library') => {
    setError(null);
    setDenied(null);
    const perm = source === 'camera'
      ? await ImagePicker.requestCameraPermissionsAsync().catch(() => null)
      : await ImagePicker.requestMediaLibraryPermissionsAsync().catch(() => null);
    if (!perm?.granted) { setDenied(source); return; }
    const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], allowsEditing: true, aspect: [1, 1], quality: 1, exif: false };
    let result: ImagePicker.ImagePickerResult;
    try {
      result = source === 'camera' ? await ImagePicker.launchCameraAsync(opts) : await ImagePicker.launchImageLibraryAsync(opts);
    } catch {
      setError(source === 'camera' ? 'The camera could not be opened on this phone. Choose a photo instead.'
        : 'Your photos could not be opened. Please try again.');
      return;
    }
    if (result.canceled || !result.assets?.[0]) return;
    const a = result.assets[0];
    const problem = pickProblem(a);
    if (problem) { setError(problem); return; }
    const id = ++job.current;
    setState('preparing');
    try {
      const p = await prepare(a.uri, a.width ?? 0, a.height ?? 0, id);
      if (!p || id !== job.current) return;
      setPrepared(p);
      setState('preview');
    } catch {
      if (id !== job.current) return;
      setState('error');
      setError('That photo could not be prepared. Choose another one.');
    }
  };

  const save = async () => {
    if (!prepared) return;
    const id = ++job.current;
    const ctl = new AbortController();
    abort.current = ctl;
    setState('uploading');
    setError(null);
    try {
      const r = await api<SaveResponse>('/profile/avatar', { method: 'PUT', body: { image: prepared.dataUrl }, timeoutMs: 45000, signal: ctl.signal });
      if (id !== job.current) return;
      qc.setQueryData(avatarKey(r.version), prepared.dataUrl);      // no second download
      await refresh();                                              // user.picture -> every Avatar
      qc.invalidateQueries({ queryKey: ['profile'] });
      setPrepared(null);
      setState('saved');
      toast.show('Profile photo saved', 'success');
    } catch (e) {
      if (id !== job.current) return;
      const ae = e instanceof ApiError ? e : null;
      const status = ae ? (ae.network ? null : ae.status) : 0;
      setRetryable(canRetryUpload(status));
      setError(photoError(status));
      setState('error');
    } finally {
      if (abort.current === ctl) abort.current = null;
    }
  };

  const cancel = async () => {
    const wasUploading = state === 'uploading';
    job.current++;
    abort.current?.abort();
    setPrepared(null);
    setError(null);
    setState('idle');
    // An upload that already reached the server may still have been saved: show what is stored.
    if (wasUploading) await refresh().catch(() => {});
  };

  const remove = async () => {
    const id = ++job.current;
    setState('uploading');
    setError(null);
    try {
      await api('/profile/avatar', { method: 'DELETE' });
      if (id !== job.current) return;
      await refresh();
      qc.invalidateQueries({ queryKey: ['profile'] });
      setState('idle');
      toast.show('Profile photo removed', 'success');
    } catch (e) {
      if (id !== job.current) return;
      const ae = e instanceof ApiError ? e : null;
      setRetryable(false);
      setError(ae?.network ? "You're offline. Your photo was not removed." : 'Your photo could not be removed. Please try again.');
      setState('error');
    }
  };

  const busy = state === 'preparing' || state === 'uploading';

  return (
    <Screen testID="settings-photo-screen">
      <BackHeader title="Profile photo" testID="settings-photo-title" />
      <View style={styles.center}>
        <Avatar name={user?.name} picture={user?.picture} previewUri={prepared?.dataUrl} size={128} testID="photo-avatar" />
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 10, textAlign: 'center' }} testID="photo-status"
          accessibilityLiveRegion="polite">
          {state === 'preparing' ? 'Preparing your photo…'
            : state === 'uploading' ? 'Saving…'
            : state === 'preview' ? 'Preview. Save it, or choose another photo.'
            : hasPhoto ? 'This photo is shown on your profile and Home.'
            : 'No photo yet: your initials are shown.'}
        </AppText>
        {busy ? <ActivityIndicator color={colors.brand} style={{ marginTop: 8 }} /> : null}
      </View>

      {state === 'preview' ? (
        <View style={styles.actions}>
          <Button label="Save photo" icon="check" onPress={save} testID="photo-save" />
          <Button label="Choose another" variant="secondary" onPress={() => pick('library')} testID="photo-repick" />
          <Button label="Cancel" variant="ghost" onPress={cancel} testID="photo-cancel" />
        </View>
      ) : busy ? (
        <View style={styles.actions}>
          <Button label="Cancel" variant="secondary" onPress={cancel} testID="photo-cancel" />
        </View>
      ) : (
        <View style={styles.actions}>
          <Button label={hasPhoto ? 'Choose a new photo' : 'Choose a photo'} icon="image-outline" onPress={() => pick('library')} testID="photo-pick-library" />
          <Button label="Take a photo" icon="camera-outline" variant="secondary" onPress={() => pick('camera')} testID="photo-pick-camera" />
          {hasPhoto ? <Button label="Remove photo" variant="ghost" onPress={remove} testID="photo-remove" /> : null}
        </View>
      )}

      {error ? (
        <View style={styles.notice} testID="photo-error">
          <AppText variant="body" color={colors.onErrorSoft}>{error}</AppText>
          {retryable && prepared ? <Button label="Try again" variant="secondary" size="md" onPress={save} testID="photo-retry" /> : null}
        </View>
      ) : null}
      {denied ? (
        <View style={styles.notice} testID="photo-denied">
          <AppText variant="body">{denied === 'camera' ? 'Vocabist needs camera access to take a photo.' : 'Vocabist needs access to your photos to choose one.'}</AppText>
          <View style={{ flexDirection: 'row', gap: 12 }}>
            <Button label="Open settings" variant="secondary" size="md" onPress={() => Linking.openSettings()} testID="photo-open-settings" />
            <Button label="Try again" variant="ghost" size="md" onPress={() => pick(denied)} testID="photo-permission-retry" />
          </View>
        </View>
      ) : null}

      <AppText variant="caption" color={colors.muted} style={{ marginTop: 24 }} testID="photo-privacy">
        Your photo is cropped to a square and made smaller on this phone, then stored with your account.
        Only you can see it in the app. Removing it, or deleting your account, deletes it.
      </AppText>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  center: { alignItems: 'center', marginTop: t.spacing.xl },
  actions: { gap: t.spacing.md, marginTop: t.spacing.xl },
  notice: { gap: t.spacing.sm, marginTop: t.spacing.lg, padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.border },
}));
