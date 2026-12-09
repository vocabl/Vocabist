// Pure profile-photo rules (no React or native imports; tested with node --test).

/** Side of the uploaded square photo, in pixels (sharp at the largest avatar size, 3x of 96 pt). */
export const AVATAR_PX = 512;
/** The server accepts at most 300 KB; JPEG at these qualities is usually 40-120 KB at 512 px. */
export const MAX_UPLOAD_BYTES = 300 * 1024;
export const JPEG_QUALITIES = [0.82, 0.65, 0.5];
/** Originals larger than this are refused before any work (e.g. a panorama or a RAW export). */
export const MAX_SOURCE_PIXELS = 60_000_000;

/** users.picture for a photo uploaded to Vocabist: a version, not a URL (the image itself is
 * fetched from GET /profile/avatar, for the signed-in owner only). */
export const OWN_PREFIX = 'vocabist-avatar:';

export function isOwnAvatar(picture: string | null | undefined): picture is string {
  return typeof picture === 'string' && picture.startsWith(OWN_PREFIX);
}

/** What to draw: 'own' (fetch our photo), 'url' (an external picture such as Google's), 'none'. */
export function avatarKind(picture: string | null | undefined): 'own' | 'url' | 'none' {
  if (isOwnAvatar(picture)) return 'own';
  return typeof picture === 'string' && /^https:\/\//.test(picture) ? 'url' : 'none';
}

export function initials(name?: string | null): string {
  const parts = (name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

/** The centred square to crop when the picker returned a non-square image. */
export function centerSquare(width: number, height: number): { originX: number; originY: number; width: number; height: number } {
  const side = Math.max(1, Math.floor(Math.min(width, height)));
  return { originX: Math.floor((width - side) / 2), originY: Math.floor((height - side) / 2), width: side, height: side };
}

/** Decoded size of a base64 string, in bytes. */
export function base64Bytes(b64: string): number {
  const clean = b64.replace(/\s+/g, '');
  const pad = clean.endsWith('==') ? 2 : clean.endsWith('=') ? 1 : 0;
  return Math.floor((clean.length * 3) / 4) - pad;
}

export type PickedImage = { width?: number | null; height?: number | null; mimeType?: string | null; fileSize?: number | null };

/** Why a picked image cannot be used, or null. Any image type the phone can decode is accepted
 * (HEIC included): it is converted to JPEG before upload. */
export function pickProblem(a: PickedImage | null | undefined): string | null {
  if (!a) return 'No photo was chosen.';
  if (a.mimeType && !a.mimeType.startsWith('image/')) return 'Choose a photo (JPEG, PNG, HEIC or WebP).';
  if (a.mimeType === 'image/gif' || a.mimeType === 'image/svg+xml') return 'Choose a photo (JPEG, PNG, HEIC or WebP).';
  const w = a.width ?? 0, h = a.height ?? 0;
  if (w && h && Math.min(w, h) < 64) return 'That photo is too small. Choose one at least 64 pixels wide.';
  if (w && h && w * h > MAX_SOURCE_PIXELS) return 'That photo is too large to prepare. Choose another one.';
  return null;
}

export type UploadState = 'idle' | 'preparing' | 'preview' | 'uploading' | 'saved' | 'error';

/** Message for a failed photo request (status null = never reached the server). */
export function photoError(status: number | null): string {
  if (status === null) return "You're offline. Your photo was not saved; try again when connected.";
  if (status === 413) return 'That photo is too large. Choose another one.';
  if (status === 415) return 'That file is not a photo Vocabist can use. Choose a JPEG, PNG, HEIC or WebP photo.';
  if (status === 422) return 'That photo could not be used. Choose another one.';
  if (status === 503) return 'Profile photos are not available right now. Your initials are shown instead.';
  return 'Your photo could not be saved. Please try again.';
}

/** A failed upload can be retried with the same prepared photo unless the photo itself was refused. */
export function canRetryUpload(status: number | null): boolean {
  return status === null || status === 0 || status >= 500;
}
