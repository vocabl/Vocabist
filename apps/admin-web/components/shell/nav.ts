// Navigation (pure data, also used by tests).
// perm: the permission the page needs (GET /api/admin/me). Hidden items are a convenience: the backend refuses anyway.
export type NavSection = 'Overview' | 'People' | 'Content' | 'Engagement' | 'Platform' | 'Governance';
export type NavItem = { href: string; label: string; icon: string; section: NavSection; perm: string };
export const SECTIONS: NavSection[] = ['Overview', 'People', 'Content', 'Engagement', 'Platform', 'Governance'];

export const NAV: NavItem[] = [
  { href: '/', label: 'Overview', icon: 'layout-dashboard', section: 'Overview', perm: 'dashboard.read' },
  { href: '/analytics', label: 'Analytics', icon: 'chart', section: 'Overview', perm: 'analytics.read' },
  { href: '/users', label: 'Users', icon: 'users', section: 'People', perm: 'users.read' },
  { href: '/support', label: 'Support', icon: 'life-buoy', section: 'People', perm: 'support.cases' },
  { href: '/subscriptions', label: 'Subscriptions', icon: 'crown', section: 'People', perm: 'billing.read_limited' },
  { href: '/vocabulary', label: 'Vocabulary', icon: 'book', section: 'Content', perm: 'content.read' },
  { href: '/content/words', label: 'Word collections', icon: 'library', section: 'Content', perm: 'content.read' },
  { href: '/comparisons', label: 'Confused words', icon: 'split', section: 'Content', perm: 'content.read' },
  { href: '/situations', label: 'Real-world English', icon: 'chat', section: 'Content', perm: 'content.read' },
  { href: '/content/listening', label: 'Listening', icon: 'headphones', section: 'Content', perm: 'content.read' },
  { href: '/content/drills', label: 'Listen and Repeat', icon: 'mic', section: 'Content', perm: 'content.read' },
  { href: '/exams', label: 'Exams', icon: 'graduation', section: 'Content', perm: 'content.read' },
  { href: '/syllabus', label: 'Exam syllabus', icon: 'graduation', section: 'Content', perm: 'content.read' },
  { href: '/jobs', label: 'Generation jobs', icon: 'workflow', section: 'Content', perm: 'ai.read' },
  { href: '/games', label: 'Games', icon: 'gamepad', section: 'Engagement', perm: 'games.read' },
  { href: '/announcements', label: 'Announcements', icon: 'megaphone', section: 'Engagement', perm: 'announcements.read' },
  { href: '/ai', label: 'AI platform', icon: 'cpu', section: 'Platform', perm: 'ai.read' },
  { href: '/flags', label: 'Feature flags', icon: 'toggle', section: 'Platform', perm: 'flags.read' },
  { href: '/health', label: 'Platform health', icon: 'activity', section: 'Platform', perm: 'dashboard.read' },
  { href: '/settings', label: 'Settings', icon: 'settings', section: 'Platform', perm: 'ai.read' },
  { href: '/audit', label: 'Audit log', icon: 'scroll', section: 'Governance', perm: 'audit.read' },
  { href: '/admins', label: 'Admins and roles', icon: 'shield', section: 'Governance', perm: 'dashboard.read' },
];

export function visibleNav(permissions: readonly string[]): NavItem[] {
  return NAV.filter((n) => permissions.includes(n.perm));
}

export function isActive(pathname: string, href: string): boolean {
  return href === '/' ? pathname === '/' : pathname === href || pathname.startsWith(`${href}/`);
}
