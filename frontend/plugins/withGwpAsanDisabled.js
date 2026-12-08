/**
 * Expo config plugin: android:gwpAsanMode="never" on <application>.
 *
 * Why: GWP-ASan (Android's sampling heap-error detector) records a stack trace on every
 * sampled free by walking frame pointers. Hermes runs JavaScript on Boost.Context fibers;
 * the fiber stacks confuse that walker, and on x86_64 it faults inside
 * android_unsafe_frame_pointer_chase (SIGSEGV, SEGV_ACCERR). The app process dies at a
 * random moment, because only a random sample of allocations is guarded.
 *   - Our crash (emulator run 48097449430, 2026-12-08): libc.so android_unsafe_frame_pointer_chase
 *     <- gwp_asan CallSiteInfo::RecordBacktrace <- GuardedPoolAllocator::deallocate <- libhermesvm.so.
 *     The earlier open crash (Phase 7.1) ended in hoost_make_fcontext, a Boost.Context frame.
 *   - Upstream: facebook/hermes#1873 (same three frames, x86_64 emulators only, still open);
 *     the attempted fix facebook/hermes#1874 was closed unmerged.
 * Turning GWP-ASan off for this app removes the faulting unwinder. It changes nothing a user
 * can see: GWP-ASan only reports memory bugs, it does not prevent them.
 * Remove this plugin once React Native ships a Hermes release with a fix for #1873.
 */
const { withAndroidManifest } = require('expo/config-plugins');

module.exports = function withGwpAsanDisabled(config) {
  return withAndroidManifest(config, (cfg) => {
    const app = cfg.modResults.manifest.application?.[0];
    if (app) {
      app.$ = { ...(app.$ || {}), 'android:gwpAsanMode': 'never' };
    }
    return cfg;
  });
};
