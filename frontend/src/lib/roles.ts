import type { Role, Workspace } from "@/api/types";

export const FALLBACK_COLOR = "#64748b";

/** Rol inicial de un workspace: el de menor `rank`. */
export function defaultRole(workspace: Workspace): Role | undefined {
  return [...workspace.roles].sort((a, b) => a.rank - b.rank)[0];
}

/** Roles de un documento: los elegidos más los que administran la KB, siempre incluidos (§2.3). */
export function withAdminRoles(roles: Role[], selected: string[]): string[] {
  return roles.filter((r) => r.can_manage_kb || selected.includes(r.key)).map((r) => r.key);
}
