// Admin 2.0 on mobile: pure helpers (the backend enforces every permission; these only explain and hide).

/** Friendly wording for the Admin 2.0 refusals (the backend decides; this only explains). */
export function adminRefusalMessage(code: unknown, fallback: string): string {
  switch (code) {
    case 'step_up_required':
      return 'This action needs you to confirm your identity. Use the admin web: the mobile admin cannot re-authenticate.';
    case 'permission_required':
      return 'Your admin role does not include this action.';
    case 'admin_session_expired':
      return 'Your admin session has ended (12-hour limit). Sign out and sign in again to use the admin screens.';
    case 'reason_required':
      return 'This changes a protected model (Nemotron Lightning or Bolt). Use the admin web, which asks for a reason.';
    default:
      return fallback;
  }
}

/** Whether a menu item is shown: only for a permission the backend reported in GET /admin/me. */
export function canSee(permissions: readonly string[] | undefined, perm: string): boolean {
  return Array.isArray(permissions) && permissions.includes(perm);
}
