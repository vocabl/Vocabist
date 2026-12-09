// Phase 9 addendum: profile photo. Pure rules (what to draw, crop, size, errors, retry) and the
// wiring (picker with square crop, resize and compression on the phone, preview, cancel,
// replace, remove, own-photo fetch, permission retry). Plain Node; the native picker and image
// manipulator are checked on the emulator build and on phones.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  AVATAR_PX, JPEG_QUALITIES, MAX_UPLOAD_BYTES, avatarKind, base64Bytes, canRetryUpload, centerSquare, initials,
  isOwnAvatar, photoError, pickProblem,
} from '../src/utils/avatar.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

test('what an avatar shows: own photo, a Google picture, or initials', () => {
  assert.equal(avatarKind('vocabist-avatar:0123456789abcdef'), 'own');
  assert.equal(avatarKind('https://lh3.googleusercontent.com/a/x'), 'url');
  assert.equal(avatarKind('http://insecure.example/x.png'), 'none');          // never plain http
  assert.equal(avatarKind('/api/profile/avatar'), 'none');
  assert.equal(avatarKind(null), 'none');
  assert.equal(isOwnAvatar('vocabist-avatar:x'), true);
  assert.deepEqual(['Ada Lovelace', 'ada', '  ', null, 'Jean Paul Sartre'].map(initials), ['AL', 'A', '?', '?', 'JS']);
});

test('the photo is cropped to a centred square, then made small', () => {
  assert.deepEqual(centerSquare(4000, 3000), { originX: 500, originY: 0, width: 3000, height: 3000 });
  assert.deepEqual(centerSquare(1080, 1920), { originX: 0, originY: 420, width: 1080, height: 1080 });
  assert.deepEqual(centerSquare(800, 800), { originX: 0, originY: 0, width: 800, height: 800 });
  assert.equal(AVATAR_PX, 512);
  assert.equal(MAX_UPLOAD_BYTES, 300 * 1024);                                 // the server limit (avatar_images.py)
  assert.ok(JPEG_QUALITIES.every((q, i) => i === 0 || q < JPEG_QUALITIES[i - 1]));
  assert.equal(base64Bytes('QUJD'), 3);
  assert.equal(base64Bytes('QUI='), 2);
  assert.equal(base64Bytes('QQ=='), 1);
});

test('picked files are checked before any work', () => {
  assert.equal(pickProblem({ width: 3000, height: 3000, mimeType: 'image/heic' }), null);
  assert.equal(pickProblem({ width: 512, height: 512, mimeType: 'image/jpeg' }), null);
  assert.match(pickProblem({ mimeType: 'video/mp4' }), /Choose a photo/);
  assert.match(pickProblem({ mimeType: 'image/gif' }), /Choose a photo/);
  assert.match(pickProblem({ width: 40, height: 40 }), /too small/);
  assert.match(pickProblem({ width: 12000, height: 12000 }), /too large/);
  assert.match(pickProblem(null), /No photo/);
});

test('upload failures: clear messages, retry only when the photo itself was fine', () => {
  assert.match(photoError(null), /offline/);
  assert.match(photoError(413), /too large/);
  assert.match(photoError(415), /JPEG, PNG, HEIC or WebP/);
  assert.match(photoError(503), /initials/);
  for (const s of [null, 0, 500, 502, 503, 504]) assert.equal(canRetryUpload(s), true, String(s));
  for (const s of [400, 401, 413, 415, 422]) assert.equal(canRetryUpload(s), false, String(s));
});

test('photo screen: square crop, resize on the phone, preview, cancel, replace and remove', () => {
  const s = src('app/settings/photo.tsx');
  assert.match(s, /allowsEditing: true, aspect: \[1, 1\]/);                  // the system crop / reposition
  assert.match(s, /exif: false/);                                            // location and camera data are not read
  assert.match(s, /ctx = ctx\.crop\(centerSquare\(width, height\)\)/);
  assert.match(s, /ctx = ctx\.resize\(\{ width: AVATAR_PX, height: AVATAR_PX \}\)/);
  assert.match(s, /format: SaveFormat\.JPEG/);                               // HEIC and PNG become JPEG
  assert.match(s, /previewUri=\{prepared\?\.dataUrl\}/);
  for (const id of ['photo-save', 'photo-cancel', 'photo-repick', 'photo-pick-library', 'photo-pick-camera', 'photo-remove',
    'photo-retry', 'photo-open-settings', 'photo-permission-retry', 'photo-privacy']) assert.match(s, new RegExp(`testID="${id}"`), id);
  assert.match(s, /api<SaveResponse>\('\/profile\/avatar', \{ method: 'PUT'[^)]*signal: ctl\.signal \}\)/);
  assert.match(s, /abort\.current\?\.abort\(\);/);
  assert.match(s, /api\('\/profile\/avatar', \{ method: 'DELETE' \}\)/);
  assert.match(s, /if \(id !== job\.current\) return;/);                     // a cancelled job never lands
  assert.match(s, /qc\.setQueryData\(avatarKey\(r\.version\), prepared\.dataUrl\)/);
  assert.match(src('src/api/client.ts'), /timeoutMs,\s*signal,\s*\)/);
  assert.match(src('src/startup/startup.ts'), /signal\?\.addEventListener\('abort', \(\) => controller\.abort\(\), \{ once: true \}\)/);
});

test('every avatar uses the same source: own photo fetched for the owner only, initials otherwise', () => {
  const h = src('src/hooks/useAvatarSource.ts');
  assert.match(h, /api<\{ image: string \}>\('\/profile\/avatar'\)/);         // no user id in the path
  assert.match(h, /staleTime: Infinity/);
  const a = src('src/components/Avatar.tsx');
  assert.match(a, /useAvatarSource\(previewUri \? null : picture\)/);
  assert.match(a, /onError=\{\(\) => setFailed\(source\)\}/);                  // a broken photo shows initials
  assert.match(src('app/(tabs)/home.tsx'), /<Avatar/);
  assert.match(src('app/(tabs)/profile.tsx'), /onPress=\{\(\) => go\('\/settings\/photo'\)\}/);
  assert.match(src('app/settings/account.tsx'), /testID="account-photo"/);
  assert.match(src('app/_layout.tsx'), /<Stack\.Screen name="settings\/photo"/);
});

test('permission texts and the privacy policy say profile photos are stored', () => {
  const app = JSON.parse(src('app.json'));
  const picker = app.expo.plugins.find((p) => Array.isArray(p) && p[0] === 'expo-image-picker')[1];
  assert.match(picker.photosPermission, /profile photo for your account \(stored until you remove it\)/);
  assert.match(picker.cameraPermission, /profile photo/);
  assert.match(app.expo.ios.infoPlist.NSPhotoLibraryUsageDescription, /profile photo/);
  assert.ok(app.expo.ios.privacyManifests.NSPrivacyCollectedDataTypes.some((t) => t.NSPrivacyCollectedDataType === 'NSPrivacyCollectedDataTypePhotosorVideos'));
  const p = src('app/legal/privacy.tsx');
  assert.match(p, /Profile photo, if you add one/);
  assert.match(p, /Photos and documents you scan are processed and not stored/);
  assert.doesNotMatch(p, /then deleted from your phone/);                   // speaking: kept for playback (Phase 7)
  assert.ok(JSON.parse(src('package.json')).dependencies['expo-image-manipulator']);
});
