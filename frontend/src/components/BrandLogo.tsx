import React from 'react';
import { Image } from 'react-native';

/**
 * The approved Vocabist logo (final and locked; only the owner can change it). It is the
 * owner's own artwork with the background removed (assets/brand/vocabist-logo.png, built by
 * scripts/brand/make_brand_assets.py from assets/brand/source/vocabist-logo-original.jpg).
 * Never redraw the wordmark with a font: always use this component.
 */
export const LOGO_ASPECT = 1225 / 349;   // assets/brand/manifest.json, brand/vocabist-logo.png

const LOGO = require('../../assets/brand/vocabist-logo.png');

export function BrandLogo({ width, testID = 'brand-logo' }: { width: number; testID?: string }) {
  return (
    <Image
      source={LOGO}
      style={{ width, height: width / LOGO_ASPECT }}
      resizeMode="contain"
      accessible
      accessibilityRole="image"
      accessibilityLabel="Vocabist"
      testID={testID}
    />
  );
}
