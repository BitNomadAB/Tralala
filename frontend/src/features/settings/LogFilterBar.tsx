import { Search } from "lucide-react";
import { useCallback, useId } from "react";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/input";
import type { LogOutcome } from "@/lib/types";
import { isFiltered, isStatusCode, NO_FILTERS, type LogPageFilters } from "./logSelection";
import { useTypedFilter } from "./useTypedFilter";

const OUTCOME_CHOICES: readonly { value: LogOutcome | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "error", label: "Errors" },
  { value: "refused", label: "Refused" },
  { value: "ok", label: "OK" },
];

const anyText = () => true;
const codeOrNothing = (draft: string) => draft === "" || isStatusCode(draft);

/**
 * The filters over the table: free text, the days from and to, the outcome and an HTTP code. The
 * two typed ones ask the server once the typing pauses; the others at once. Each change goes to
 * `onChange`, which starts the list again at its first page.
 */
export function LogFilterBar({
  filters,
  onChange,
}: {
  filters: LogPageFilters;
  onChange: (change: Partial<LogPageFilters>) => void;
}) {
  const id = useId();
  const commitText = useCallback((q: string) => onChange({ q }), [onChange]);
  const commitCode = useCallback((status: string) => onChange({ status }), [onChange]);
  const [text, setText] = useTypedFilter(filters.q, commitText, anyText);
  const [code, setCode] = useTypedFilter(filters.status, commitCode, codeOrNothing);
  const codeError =
    code.length >= 3 && !codeOrNothing(code) ? "Enter a code from 100 to 599." : null;

  return (
    <div className="flex flex-wrap items-start gap-3">
      <div className="min-w-56 flex-1">
        <Field label="Search" htmlFor={`${id}-q`}>
          <div className="relative">
            <Search
              size={14}
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <Input
              id={`${id}-q`}
              type="search"
              className="pl-8"
              placeholder="Text, address or request id"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </div>
        </Field>
      </div>
      <Field label="From" htmlFor={`${id}-from`}>
        <Input
          id={`${id}-from`}
          type="date"
          className="w-auto"
          value={filters.from}
          max={filters.to || undefined}
          onChange={(event) => onChange({ from: event.target.value })}
        />
      </Field>
      <Field label="To" htmlFor={`${id}-to`}>
        <Input
          id={`${id}-to`}
          type="date"
          className="w-auto"
          value={filters.to}
          min={filters.from || undefined}
          onChange={(event) => onChange({ to: event.target.value })}
        />
      </Field>
      <Field label="Outcome" htmlFor={`${id}-outcome`}>
        <Select
          id={`${id}-outcome`}
          className="w-auto"
          value={filters.outcome}
          onChange={(event) => {
            const choice = OUTCOME_CHOICES.find((option) => option.value === event.target.value);
            onChange({ outcome: choice?.value ?? "" });
          }}
        >
          {OUTCOME_CHOICES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </Select>
      </Field>
      <div className="w-28">
        <Field label="HTTP code" htmlFor={`${id}-status`} error={codeError}>
          <Input
            id={`${id}-status`}
            inputMode="numeric"
            maxLength={3}
            placeholder="Any"
            value={code}
            onChange={(event) => setCode(event.target.value.trim())}
          />
        </Field>
      </div>
      {isFiltered(filters) ? (
        <Button variant="ghost" size="sm" className="mt-6" onClick={() => onChange(NO_FILTERS)}>
          Clear filters
        </Button>
      ) : null}
    </div>
  );
}
