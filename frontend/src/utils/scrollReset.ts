/**
 * Scroll-position reset rules for every scrollable on every screen (pure; no React Native
 * import, so it is unit-tested in Node: tests/scroll-reset.test.mjs).
 *
 * Rule: a screen always starts at offset 0 when the user enters or re-enters it.
 *   - blur  (another screen, tab or modal takes over): reset while it is hidden, so returning
 *           never shows the old offset for a frame;
 *   - focus (the screen is shown again): reset once more, for views that could not move
 *           while hidden; a no-op when already at 0;
 *   - tabPress on the tab that is already selected: animated scroll to the top (the one
 *           visible reset, which the user asked for). A press on another tab does nothing
 *           here; that tab's own focus event resets it.
 * Nothing else triggers a reset: no timers, no re-render hooks, no scroll listeners, so a user
 * who is reading or scrolling on the current screen is never interrupted.
 *
 * Used by src/components/Scrollable.tsx (ScrollView, FlatList, SectionList,
 * KeyboardAwareScrollView), which every screen imports instead of the React Native versions.
 */

export type NavLike = {
  addListener: (type: string, callback: (e?: unknown) => void) => (() => void) | undefined;
  isFocused: () => boolean;
  getState?: () => { type?: string } | undefined;
};

/** Scroll any React Native scrollable (or a wrapper of one) to its start. True if it could. */
export function scrollToStart(node: unknown, animated: boolean): boolean {
  const n = node as Record<string, any> | null | undefined;
  if (!n) return false;
  if (typeof n.scrollToOffset === 'function') {            // FlatList, VirtualizedList
    n.scrollToOffset({ offset: 0, animated });
    return true;
  }
  if (typeof n.scrollTo === 'function') {                  // ScrollView, KeyboardAwareScrollView
    n.scrollTo({ x: 0, y: 0, animated });
    return true;
  }
  const responder = typeof n.getScrollResponder === 'function' ? n.getScrollResponder() : null;
  if (responder && typeof responder.scrollTo === 'function') {   // SectionList
    responder.scrollTo({ x: 0, y: 0, animated });
    return true;
  }
  return false;
}

/**
 * Subscribe one scrollable to its screen's navigation events. Returns the unsubscribe function;
 * call it on unmount (the React hook does), so listeners never accumulate.
 */
export function attachScrollReset(nav: NavLike | null | undefined, getNode: () => unknown): () => void {
  if (!nav || typeof nav.addListener !== 'function') return () => {};
  const subs: ((() => void) | undefined)[] = [
    nav.addListener('blur', () => { scrollToStart(getNode(), false); }),
    nav.addListener('focus', () => { scrollToStart(getNode(), false); }),
  ];
  let inTabs = false;
  try {
    inTabs = nav.getState?.()?.type === 'tab';
  } catch {
    inTabs = false;
  }
  if (inTabs) {
    // Emitted before the tab changes: focused only when the selected tab is pressed again.
    subs.push(nav.addListener('tabPress', () => { if (nav.isFocused()) scrollToStart(getNode(), true); }));
  }
  return () => { for (const u of subs) u?.(); };
}

/**
 * For content that changes in place on the same screen (the next onboarding step, the next
 * practice question, another review filter): reset when the key changes, not on first render.
 */
export function makeKeyReset(getNode: () => unknown) {
  let last: unknown = Symbol('unset');
  return (key: unknown) => {
    const first = typeof last === 'symbol';
    const changed = !first && !Object.is(last, key);
    last = key;
    if (changed) scrollToStart(getNode(), false);
    return changed;
  };
}
