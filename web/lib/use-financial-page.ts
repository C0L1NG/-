"use client";

import { useEffect, useState } from "react";
import { adminGet } from "./admin-api";
import type { NetworkDetailPage } from "./api-contract.generated";

// Only a refresh of the same query may reuse its snapshot. Never publish stale
// results from another period, page, parent or search.
export function useFinancialPage(
  path: string | null,
  revision: number,
  failure: string,
  setPage: (page: number) => void,
) {
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState<{
    key: string;
    data?: NetworkDetailPage;
    error: string;
    loading: boolean;
  }>();
  useEffect(() => {
    if (!path) {
      setState(undefined);
      return;
    }
    const controller = new AbortController();
    setState((old) => ({
      key: path,
      data: old?.key === path ? old.data : undefined,
      error: "",
      loading: true,
    }));
    adminGet<NetworkDetailPage>(path, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setState({ key: path, data: result, error: "", loading: false });
        if (result.page > Math.max(1, result.totalPages))
          setPage(Math.max(1, result.totalPages));
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setState({ key: path, error: failure, loading: false });
      });
    return () => controller.abort();
  }, [path, revision, retry, failure, setPage]);
  const current = state?.key === path ? state : undefined;
  return {
    data: current?.data,
    loading: Boolean(path) && (current?.loading ?? true),
    error: current?.error ?? "",
    setRetry,
  };
}
