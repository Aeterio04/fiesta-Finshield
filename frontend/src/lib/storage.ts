export type FinShieldRoleId =
  | "bank_a"
  | "bank_b"
  | "bank_c"
  | "bank_d"
  | "consortium"
  | "security"
  | "evaluator";

export type TableDensity = "default" | "compact";

const ROLE_KEY = "finshield.demo_role";
const SIDEBAR_KEY = "finshield.sidebar_collapsed";
const DENSITY_KEY = "finshield.table_density";

const VALID_ROLES: ReadonlySet<string> = new Set([
  "bank_a",
  "bank_b",
  "bank_c",
  "bank_d",
  "consortium",
  "security",
  "evaluator",
]);

export function readStoredRole(): FinShieldRoleId {
  try {
    const raw = window.localStorage.getItem(ROLE_KEY);
    if (raw && VALID_ROLES.has(raw)) {
      return raw as FinShieldRoleId;
    }
  } catch {
    // Storage unavailable (private mode or sandboxed test)
  }
  return "bank_a";
}

export function writeStoredRole(role: FinShieldRoleId): void {
  try {
    window.localStorage.setItem(ROLE_KEY, role);
  } catch {
    // Ignore storage write error
  }
}

export function readSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === "true";
  } catch {
    return false;
  }
}

export function writeSidebarCollapsed(collapsed: boolean): void {
  try {
    window.localStorage.setItem(SIDEBAR_KEY, collapsed ? "true" : "false");
  } catch {
    // Ignore storage write error
  }
}

export function readTableDensity(): TableDensity {
  try {
    return window.localStorage.getItem(DENSITY_KEY) === "compact" ? "compact" : "default";
  } catch {
    return "default";
  }
}

export function writeTableDensity(density: TableDensity): void {
  try {
    window.localStorage.setItem(DENSITY_KEY, density);
  } catch {
    // Ignore storage write error
  }
}
