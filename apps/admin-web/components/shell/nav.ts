// Navigation (pure data, also used by tests).
// perm: the permission the page needs (GET /api/admin/me). Hidden items are a convenience: the backend refuses anyway.
export type NavItem = { href: string; label: string; icon: string; section: 'Overview' | 'Content' | 'Platform'; perm: string };

export const NAV: NavItem[] = [
  { href: '/', label: 'Overview', icon: 'layout-dashboard', section: 'Overview', perm: 'dashboard.read' },
  { href: '/analytics', label: 'Analytics', icon: 'chart', section: 'Overview', perm: 'analytics.read' },
  { href: '/users', label: 'Users', icon: 'users', section: 'Overview', perm: 'billing.read_limited' },
  { href: '/vocabulary', label: 'Vocabulary', icon: 'book', section: 'Content', perm: 'content.read' },
  { href: '/comparisons', label: 'Confused words', icon: 'split', section: 'Content', perm: 'content.read' },
  { href: '/situations', label: 'Real-world English', icon: 'chat', section: 'Content', perm: 'content.read' },
  { href: '/ai', label: 'AI platform', icon: 'cpu', section: 'Platform', perm: 'ai.read' },
  { href: '/health', label: 'Platform health', icon: 'activity', section: 'Platform', perm: 'dashboard.read' },
  { href: '/settings', label: 'Settings', icon: 'settings', section: 'Platform', perm: 'ai.read' },
];

export function visibleNav(permissions: readonly string[]): NavItem[] {
  return NAV.filter((n) => permissions.includes(n.perm));
}

export function isActive(pathname: string, href: string): boolean {
  return href === '/' ? pathname === '/' : pathname === href || pathname.startsWith(`${href}/`);
}
