'use client';

// The signed-in administrator's roles and permissions (from GET /api/admin/me, read server-side by the layout).
// Used to hide navigation and controls the backend would refuse. The backend enforces every permission; hiding
// here is a convenience, never a control.
import { createContext, useContext, type ReactNode } from 'react';

export type AdminInfo = {
  email: string;
  roles: string[];
  permissions: string[];
  stepUpMethods: string[];
  configurationProblems: string[];
};

const Ctx = createContext<AdminInfo>({ email: '', roles: [], permissions: [], stepUpMethods: [], configurationProblems: [] });

export function AdminProvider({ value, children }: { value: AdminInfo; children: ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAdmin(): AdminInfo & { can: (perm: string) => boolean } {
  const v = useContext(Ctx);
  return { ...v, can: (perm: string) => v.permissions.includes(perm) };
}

/** Renders children only when the administrator holds the permission. */
export function Can({ perm, children, fallback = null }: { perm: string; children: ReactNode; fallback?: ReactNode }) {
  return useAdmin().can(perm) ? <>{children}</> : <>{fallback}</>;
}
