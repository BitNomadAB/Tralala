import { keepPreviousData, skipToken, useQuery } from "@tanstack/react-query";
import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type KeyboardEvent,
  type RefObject,
} from "react";
import { flushSync } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import {
  allRows,
  boardsText,
  findGroups,
  findText,
  FIND_DELAY_MS,
  nextActive,
  type FindGroup,
  type FindRow,
} from "./findRules";

/** What the list under the field shows. */
export type FindState =
  | { kind: "closed" }
  | { kind: "searching" }
  | { kind: "failed" }
  | { kind: "none"; boards: string | null }
  | { kind: "rows"; groups: FindGroup[]; boards: string | null };

/**
 * The search field's state: the text, the text the server is asked about (a short wait after the
 * last key press, in the query key, so a newer text aborts the request for an older one), whether
 * the list is open, the highlighted row, and on a narrow screen whether the field is shown. The
 * component owns `input`, the field, which `focusField` moves the focus into.
 */
export function useFind(input: RefObject<HTMLInputElement | null>) {
  const navigate = useNavigate();
  const location = useLocation();
  const [typed, setTyped] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [expanded, setExpanded] = useState(false);

  const current = findText(typed);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setAsked(current);
    }, FIND_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [current]);

  const query = useQuery({
    queryKey: keys.find(asked),
    queryFn: asked === null ? skipToken : ({ signal }) => api.find(asked, signal),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });

  // Every new answer, and every new page, starts over: the first row is highlighted again, and a
  // navigation closes the list.
  const [answered, setAnswered] = useState(query.data);
  if (answered !== query.data) {
    setAnswered(query.data);
    setActive(0);
  }
  const [place, setPlace] = useState(location.key);
  if (place !== location.key) {
    setPlace(location.key);
    setOpen(false);
  }

  const ready = query.isSuccess && !query.isPlaceholderData && asked === current;
  const state = useMemo((): FindState => {
    if (!open || current === null) return { kind: "closed" };
    // Before the first text is asked about, an answer kept from an earlier text is not shown.
    const data = asked === null ? undefined : query.data;
    if (data) {
      const groups = findGroups(data);
      if (groups.length > 0) return { kind: "rows", groups, boards: boardsText(data) };
      if (ready) return { kind: "none", boards: boardsText(data) };
    }
    if (query.isError && asked === current) return { kind: "failed" };
    return { kind: "searching" };
  }, [open, current, query.data, query.isError, ready, asked]);

  const rows = useMemo(() => (state.kind === "rows" ? allRows(state.groups) : []), [state]);
  const highlighted = Math.min(active, Math.max(0, rows.length - 1));
  // Rows kept from the answer to an earlier text stay in view while the text in the field is waited
  // for or asked about, but none of them is marked, so Enter opens nothing from that older answer.
  const highlightedRow = ready ? rows[highlighted] : undefined;

  const choose = useCallback(
    (row: FindRow) => {
      setTyped("");
      setOpen(false);
      setExpanded(false);
      void navigate(row.href);
    },
    [navigate],
  );

  /** Shows the field (on a narrow screen it is hidden until asked for) and moves focus into it. */
  const focusField = useCallback(() => {
    flushSync(() => {
      setExpanded(true);
      setOpen(true);
    });
    input.current?.focus();
    input.current?.select();
  }, [input]);

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (!open) {
        if (current !== null) {
          event.preventDefault();
          setOpen(true);
        }
        return;
      }
      const next = nextActive(event.key, highlighted, rows.length);
      if (next !== null) {
        event.preventDefault();
        setActive(next);
      }
    } else if (event.key === "Enter") {
      if (state.kind === "rows" && highlightedRow) {
        event.preventDefault();
        choose(highlightedRow);
      }
    } else if (event.key === "Escape") {
      if (state.kind !== "closed") {
        event.preventDefault();
        setOpen(false);
      } else if (typed !== "") {
        event.preventDefault();
        setTyped("");
      }
    }
  }

  return {
    typed,
    state,
    /** The answer shown is the one for the text in the field, so its count can be announced. */
    settled: ready && state.kind !== "closed",
    /** The row Enter opens: none while the rows shown answer an earlier text than the field's. */
    highlightedRow,
    expanded,
    rows,
    choose,
    focusField,
    onKeyDown,
    onChange: (value: string) => {
      setTyped(value);
      setOpen(true);
    },
    onFocus: () => {
      setOpen(true);
    },
    onBlur: () => {
      setOpen(false);
      if (typed.trim() === "") setExpanded(false);
    },
  };
}

export type FindControls = ReturnType<typeof useFind>;
