import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { parseSelection, selectionParams, type LogSelection } from "./logSelection";

/**
 * The log page's selection, kept in the address so a link (or a reload) opens the same rows.
 * `select` replaces the entry instead of adding one, so Back leaves the page instead of stepping
 * through every filter typed on it.
 */
export function useLogSelection() {
  const [params, setParams] = useSearchParams();
  const selection = parseSelection(params);
  const select = useCallback(
    (change: (current: LogSelection) => LogSelection) => {
      setParams((current) => selectionParams(change(parseSelection(current))), { replace: true });
    },
    [setParams],
  );
  return { selection, select };
}
