// Navigation (pure data, also used by tests).
export type NavItem = { href: string; label: string; icon: string; section: 'Overview' | 'Content' | 'Platform' };

export const NAV: NavItem[] = [
  { href: '/', label: 'Overview', icon: 'layout-dashboard', section: 'Overview' },
  { href: '/analytics', label: 'Analytics', icon: 'chart', section: 'Overview' },
  { href: '/users', label: 'Users', icon: 'users', section: 'Overview' },
  { href: '/vocabulary', label: 'Vocabulary', icon: 'book', section: 'Content' },
  { href: '/comparisons', label: 'Confused words', icon: 'split', section: 'Content' },
  { href: '/situations', label: 'Real-world English', icon: 'chat', section: 'Content' },
  { href: '/ai', label: 'AI platform', icon: 'cpu', section: 'Platform' },
  { href: '/health', label: 'Platform health', icon: 'activity', section: 'Platform' },
  { href: '/settings', label: 'Settings', icon: 'settings', section: 'Platform' },
];

export function isActive(pathname: string, href: string): boolean {
  return href === '/' ? pathname === '/' : pathname === href || pathname.startsWith(`${href}/`);
}
