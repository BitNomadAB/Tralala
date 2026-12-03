import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Field, Input } from "@/components/ui/input";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { ReasonButton } from "@/components/ui/reason-button";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import type { LogSettings } from "@/lib/types";
import { ConfirmDialog, type Confirmation } from "./ConfirmDialog";
import { formatCount } from "./logFormat";
import { LOG_KEY } from "./logSelection";
import { LOG_SETTINGS_KEY, useLogSettings } from "./logSettings";

/** The number of days `draft` names within the limits, or what is wrong with it. */
function readDays(draft: string, settings: LogSettings): number | string {
  const days = Number(draft.trim());
  if (
    draft.trim() === "" ||
    !Number.isInteger(days) ||
    days < settings.min_days ||
    days > settings.max_days
  ) {
    return `Enter a whole number of days from ${formatCount(settings.min_days)} to ${formatCount(settings.max_days)}.`;
  }
  return days;
}

/** What saving fewer days takes away, asked first: the removed rows cannot be brought back. */
function shorterQuestion(days: number, current: number): Confirmation {
  return {
    title: `Keep the log for ${formatCount(days)} days?`,
    consequence: `It keeps ${formatCount(current)} days now. Rows older than ${formatCount(days)} days are removed at the next cleaning and cannot be brought back.`,
    confirmLabel: `Keep ${formatCount(days)} days`,
  };
}

/**
 * How many days the log keeps its rows: the field shows the number in force and saves a new one.
 * A shorter number is asked first, since older rows go at the next cleaning; a longer one is saved
 * at once. A number outside the limits is said under the field, and so is the server's refusal.
 */
export function LogKeepDays() {
  const id = useId();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [asking, setAsking] = useState<number | null>(null);
  const settingsQuery = useLogSettings();
  const settings = settingsQuery.data;

  const save = useMutation({
    mutationFn: (days: number) => api.saveLogSettings(days),
    onSuccess: (saved) => {
      queryClient.setQueryData(LOG_SETTINGS_KEY, saved);
      void queryClient.invalidateQueries({ queryKey: LOG_KEY });
      setDraft(null);
      toast.push({
        title: `The log keeps ${formatCount(saved.keep_days)} days`,
        variant: "success",
      });
    },
    onError: (error) => {
      setProblem(describeError(error));
    },
  });

  function submit() {
    if (!settings || save.isPending) return;
    const days = readDays(draft ?? String(settings.keep_days), settings);
    if (typeof days === "string") {
      setProblem(days);
      return;
    }
    setProblem(null);
    if (days < settings.keep_days) setAsking(days);
    else if (days !== settings.keep_days) save.mutate(days);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card-surface flex flex-col gap-3 p-5">
      <h2 id={`${id}-heading`} className="text-sm font-semibold">
        How long the log keeps its rows
      </h2>
      {settingsQuery.isPending ? (
        <Placeholder what="the number of days">
          <SkeletonLine className="h-3 w-24" />
          <SkeletonLine className="h-9 w-64" />
        </Placeholder>
      ) : settings === undefined ? (
        <p className="m-0 text-xs text-[var(--muted-foreground)]">
          {`The number of days could not be read. ${describeError(settingsQuery.error)}`}
        </p>
      ) : (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
          noValidate
        >
          <div className="w-64">
            <Field
              label="Days to keep"
              htmlFor={`${id}-days`}
              error={problem}
              hint={`From ${formatCount(settings.min_days)} to ${formatCount(settings.max_days)} days; ${formatCount(settings.default_keep_days)} unless changed. Rows older than this are removed at the next cleaning.`}
            >
              <Input
                id={`${id}-days`}
                type="number"
                inputMode="numeric"
                min={settings.min_days}
                max={settings.max_days}
                value={draft ?? String(settings.keep_days)}
                onChange={(event) => {
                  setDraft(event.target.value);
                  setProblem(null);
                }}
              />
            </Field>
          </div>
          <ReasonButton type="submit" size="sm" disabledReason={save.isPending ? "Saving…" : null}>
            Save
          </ReasonButton>
        </form>
      )}
      <ConfirmDialog
        question={asking !== null && settings ? shorterQuestion(asking, settings.keep_days) : null}
        onCancel={() => setAsking(null)}
        onConfirm={() => {
          if (asking !== null) save.mutate(asking);
          setAsking(null);
        }}
      />
    </section>
  );
}
