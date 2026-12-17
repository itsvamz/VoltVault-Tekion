import { useQuery } from "@tanstack/react-query";
import { api } from "../core";

export type Features = {
  bulk_connector: boolean;
  battery_ledger: boolean;
  cohort_model: boolean;
};

const OFF = {
  bulk_connector: false,
  battery_ledger: false,
  cohort_model: false,
};

/** Which Battery Network parts are on. Everything is off until the server says so. */
export function useFeatures(enabled = true): Partial<Features> {
  const q = useQuery({
    queryKey: ["network-features"],
    queryFn: () => api<Features>("/battery-network/features"),
    enabled,
    staleTime: Infinity,
    retry: false,
  });
  return q.data ?? (q.isError ? OFF : {});
}
