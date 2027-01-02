/**
 * The Settings destinations listed on Profile. No React Native imports, so
 * tests/structure.test.mjs runs it in Node.
 *
 * Existing routes are reused: /preferences (with ?section= for one part), /paywall and the
 * legal pages. /preferences without a section still shows every preference, so older links
 * keep working.
 */

export type SettingsId = 'learning' | 'exam' | 'region' | 'appearance' | 'notifications' | 'account' | 'subscription' | 'support';

export type SettingsDestination = {
  id: SettingsId;
  title: string;
  subtitle: string;
  href: string;
  icon: string;
  testID: string;
};

/** Parts of /preferences that can be opened on their own. */
export const PREFERENCE_SECTIONS = ['region', 'appearance', 'notifications'] as const;
export type PreferenceSection = (typeof PREFERENCE_SECTIONS)[number];

export function preferenceSection(v: unknown): PreferenceSection | null {
  const s = Array.isArray(v) ? v[0] : v;
  return typeof s === 'string' && (PREFERENCE_SECTIONS as readonly string[]).includes(s) ? (s as PreferenceSection) : null;
}

export function settingsDestinations(o: { planLine: string; supportEmail?: string | null; appearanceLine?: string; examLine?: string }): SettingsDestination[] {
  return [
    { id: 'learning', title: 'Learning preferences', subtitle: 'Level, daily goal, goals, exam and pronunciation',
      href: '/settings/learning', icon: 'school-outline', testID: 'settings-learning' },
    // Exam preferences reuse the existing exam catalogue (/exams), the same screen
    // "Exam goal" inside Learning preferences opens. No new screen is introduced.
    { id: 'exam', title: 'Exam preferences', subtitle: o.examLine ?? 'Choose the test you are preparing for',
      href: '/exams', icon: 'certificate-outline', testID: 'settings-exam' },
    { id: 'region', title: 'Language & region', subtitle: 'Country, languages, time zone, formats',
      href: '/preferences?section=region', icon: 'earth', testID: 'profile-preferences' },
    { id: 'appearance', title: 'Appearance', subtitle: o.appearanceLine ?? 'System',
      href: '/preferences?section=appearance', icon: 'palette-outline', testID: 'settings-appearance' },
    // Reminders are not built yet: the destination says so instead of offering switches that do nothing.
    { id: 'notifications', title: 'Notifications', subtitle: "Reminders aren't available yet",
      href: '/preferences?section=notifications', icon: 'bell-outline', testID: 'settings-notifications' },
    { id: 'account', title: 'Account & security', subtitle: 'Name, password, sign out, delete account',
      href: '/settings/account', icon: 'shield-account-outline', testID: 'settings-account' },
    { id: 'subscription', title: 'Subscription', subtitle: o.planLine,
      href: '/paywall', icon: 'crown-outline', testID: 'plan-open' },
    { id: 'support', title: 'Support & legal', subtitle: o.supportEmail ? 'Privacy policy, terms and contact' : 'Privacy policy and terms',
      href: '/settings/support', icon: 'lifebuoy', testID: 'settings-support' },
  ];
}
