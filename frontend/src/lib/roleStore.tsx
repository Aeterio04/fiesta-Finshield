import React, { createContext, useCallback, useContext, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  type FinShieldRoleId,
  readSidebarCollapsed,
  readStoredRole,
  readTableDensity,
  type TableDensity,
  writeSidebarCollapsed,
  writeStoredRole,
  writeTableDensity,
} from "@/lib/storage";

export interface RoleOption {
  id: FinShieldRoleId;
  label: string;
  shortLabel: string;
  bankId: "bank_A" | "bank_B" | "bank_C" | "bank_D" | null;
  bankLetter: "A" | "B" | "C" | "D" | null;
}

export const ROLE_OPTIONS: readonly RoleOption[] = [
  { id: "bank_a", label: "Bank A Investigator", shortLabel: "Bank A", bankId: "bank_A", bankLetter: "A" },
  { id: "bank_b", label: "Bank B Investigator", shortLabel: "Bank B", bankId: "bank_B", bankLetter: "B" },
  { id: "bank_c", label: "Bank C Investigator", shortLabel: "Bank C", bankId: "bank_C", bankLetter: "C" },
  { id: "bank_d", label: "Bank D Investigator", shortLabel: "Bank D", bankId: "bank_D", bankLetter: "D" },
  { id: "consortium", label: "Consortium Operator", shortLabel: "Consortium", bankId: null, bankLetter: null },
  { id: "security", label: "Security Operator", shortLabel: "Security", bankId: null, bankLetter: null },
  { id: "evaluator", label: "Evaluator", shortLabel: "Evaluator", bankId: null, bankLetter: null },
];

export type PageKey =
  | "overview"
  | "alerts"
  | "network"
  | "models"
  | "privacy"
  | "typology"
  | "live";

const ROLE_ALLOWED_PAGES: Record<FinShieldRoleId, ReadonlySet<PageKey>> = {
  bank_a: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
  bank_b: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
  bank_c: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
  bank_d: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
  consortium: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
  security: new Set(["overview", "alerts", "models", "privacy", "live"]),
  evaluator: new Set(["overview", "alerts", "network", "models", "privacy", "typology", "live"]),
};

interface AppRoleContextValue {
  role: FinShieldRoleId;
  roleOption: RoleOption;
  setRole: (next: FinShieldRoleId) => void;
  canAccessPage: (page: PageKey) => boolean;
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (next: boolean) => void;
  toggleSidebar: () => void;
  tableDensity: TableDensity;
  setTableDensity: (next: TableDensity) => void;
}

const AppRoleContext = createContext<AppRoleContextValue | null>(null);

export function AppRoleProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [role, setRoleState] = useState<FinShieldRoleId>(() => readStoredRole());
  const [sidebarCollapsed, setSidebarState] = useState<boolean>(() => readSidebarCollapsed());
  const [tableDensity, setDensityState] = useState<TableDensity>(() => readTableDensity());

  const setRole = useCallback(
    (next: FinShieldRoleId) => {
      if (next === role) return;
      // Cancel active queries and purge cache BEFORE updating role state so stale data never renders
      void queryClient.cancelQueries();
      queryClient.clear();
      writeStoredRole(next);
      setRoleState(next);
    },
    [queryClient, role],
  );

  const setSidebarCollapsed = useCallback((next: boolean) => {
    writeSidebarCollapsed(next);
    setSidebarState(next);
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarState((prev) => {
      const next = !prev;
      writeSidebarCollapsed(next);
      return next;
    });
  }, []);

  const setTableDensity = useCallback((next: TableDensity) => {
    writeTableDensity(next);
    setDensityState(next);
  }, []);

  const canAccessPage = useCallback(
    (page: PageKey) => ROLE_ALLOWED_PAGES[role].has(page),
    [role],
  );

  const roleOption = useMemo(
    () => ROLE_OPTIONS.find((r) => r.id === role) ?? ROLE_OPTIONS[0]!,
    [role],
  );

  const value = useMemo<AppRoleContextValue>(
    () => ({
      role,
      roleOption,
      setRole,
      canAccessPage,
      sidebarCollapsed,
      setSidebarCollapsed,
      toggleSidebar,
      tableDensity,
      setTableDensity,
    }),
    [role, roleOption, setRole, canAccessPage, sidebarCollapsed, setSidebarCollapsed, toggleSidebar, tableDensity, setTableDensity],
  );

  return <AppRoleContext.Provider value={value}>{children}</AppRoleContext.Provider>;
}

export function useAppRole(): AppRoleContextValue {
  const ctx = useContext(AppRoleContext);
  if (!ctx) {
    throw new Error("useAppRole must be used inside AppRoleProvider");
  }
  return ctx;
}
