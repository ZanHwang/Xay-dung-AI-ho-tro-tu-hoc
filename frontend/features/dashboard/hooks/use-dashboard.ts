"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { dashboardStore, type DashboardData } from "@/features/dashboard/services/dashboard-store";

export type { DashboardData };

export function useDashboard() {
  // Shared across every mount of this hook (see dashboard-store.ts) - a
  // revisit to the Dashboard page (which fully unmounts when you navigate
  // away) reads the already-loaded snapshot instantly instead of refetching
  // and flashing a loading state every single time.
  const snapshot = useSyncExternalStore(dashboardStore.subscribe, dashboardStore.getSnapshot, dashboardStore.getSnapshot);

  useEffect(() => {
    void dashboardStore.ensureLoaded();
  }, []);

  const refresh = useCallback(async () => {
    await dashboardStore.refresh();
  }, []);

  return {
    data: snapshot.data,
    loading: !snapshot.loaded,
    error: snapshot.error,
    refresh,
  };
}
