import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/input";
import { QuietPlaceholder, SkeletonLine } from "@/components/ui/placeholder";
import { ReasonButton } from "@/components/ui/reason-button";
import { answered } from "@/lib/answered";
import { describeError } from "@/lib/describeError";
import { useLoopStops } from "@/lib/queries";
import type { Wait } from "@/lib/types";
import {
  SAVING,
  WAIT_HINTS,
  WAIT_LABELS,
  WAIT_REASON_FIRST,
  WAITING_REASON_MAX,
  WAITS,
} from "./ticketWork";
import type { WaitValue } from "./useCardWork";

/** The stop picker's choice for a wait that names no line of the stop list. */
const NO_STOP = "";

export const WAIT_STOP_HINT = "Optional: the line of the Loop's stop list this wait is for.";

/** Why Save the wait is held while the stop list it may name has not come. */
export const STOPS_NOT_YET = "The Loop's stop list has not come yet.";

/** Why Save the wait is held while the stop list could not be read. */
export const STOPS_UNREADABLE =
  "The Loop's stop list could not be read, so a stop cannot be named. Retry first.";

/**
 * "Mark as waiting": the kind, a required reason and, optionally, the line of the Loop's stop list
 * the wait is for, saved together. The kind takes the focus when the form opens; Cancel hands
 * `onCancel` what had the focus before, so it can go back there. The stop list is read when the
 * form opens; a Loop whose list is empty offers no stop. Until the list has come the stop's place
 * holds a field, silently (the focus is in the form and is read), and Save the wait says why it
 * waits, so a wait is not saved without the stop a person was about to name. A list that could not
 * be read is said so, with Retry, and Save the wait stays held with its reason until the list is
 * read: an unread list is not an empty one.
 */
export function WaitForm({
  boardId,
  loopId,
  pending,
  onSave,
  onCancel,
}: {
  boardId: string;
  loopId: string;
  pending: boolean;
  onSave: (value: WaitValue) => Promise<boolean>;
  onCancel: (opener: HTMLElement | null) => void;
}) {
  const [kind, setKind] = useState<Wait>("decision");
  const [reason, setReason] = useState("");
  const [stop, setStop] = useState(NO_STOP);
  const stopList = useLoopStops(boardId, loopId);
  const stopsKnown = answered(stopList);
  const stopsUnreadable = stopList.data === undefined && stopList.isError;
  const stops = stopList.data?.stops ?? [];
  // Read while the form is first drawn, before its field takes the focus: the control that opened it.
  const [opener] = useState(() =>
    document.activeElement instanceof HTMLElement ? document.activeElement : null,
  );
  const trimmed = reason.trim();

  return (
    <div className="grid gap-2 rounded-md bg-[var(--surface-raised)] p-2.5">
      <Field label="It waits for" htmlFor="ticket-wait-kind" hint={WAIT_HINTS[kind]}>
        <Select
          id="ticket-wait-kind"
          autoFocus
          value={kind}
          onChange={(event) => {
            const value = WAITS.find((wait) => wait === event.target.value);
            if (value) setKind(value);
          }}
        >
          {WAITS.map((wait) => (
            <option key={wait} value={wait}>
              {WAIT_LABELS[wait]}
            </option>
          ))}
        </Select>
      </Field>
      <Field
        label="Why (required)"
        htmlFor="ticket-wait-reason"
        hint={`What has to be answered, at most ${WAITING_REASON_MAX} characters.`}
      >
        <Textarea
          id="ticket-wait-reason"
          className="min-h-16"
          maxLength={WAITING_REASON_MAX}
          required
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </Field>
      {!stopsKnown ? (
        <QuietPlaceholder>
          <SkeletonLine className="h-3.5 w-24" />
          <SkeletonLine className="h-9" />
        </QuietPlaceholder>
      ) : stopsUnreadable ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
            The Loop&apos;s stop list could not be read: {describeError(stopList.error)}
          </p>
          <Button
            variant="secondary"
            size="sm"
            disabled={stopList.isFetching}
            onClick={() => void stopList.refetch()}
          >
            Retry
          </Button>
        </div>
      ) : stops.length > 0 ? (
        <Field label="Stop (optional)" htmlFor="ticket-wait-stop" hint={WAIT_STOP_HINT}>
          <Select
            id="ticket-wait-stop"
            value={stop}
            onChange={(event) => setStop(event.target.value)}
          >
            <option value={NO_STOP}>No stop named</option>
            {stops.map((line) => (
              <option key={line} value={line}>
                {line}
              </option>
            ))}
          </Select>
        </Field>
      ) : null}
      <div className="flex flex-wrap items-start gap-2">
        <ReasonButton
          variant="secondary"
          size="sm"
          disabledReason={
            !trimmed
              ? WAIT_REASON_FIRST
              : !stopsKnown
                ? STOPS_NOT_YET
                : stopsUnreadable
                  ? STOPS_UNREADABLE
                  : pending
                    ? SAVING
                    : null
          }
          onClick={() => {
            void onSave({
              waiting_for: kind,
              reason: trimmed,
              ...(stop === NO_STOP ? {} : { stop }),
            });
          }}
        >
          Save the wait
        </ReasonButton>
        <Button variant="ghost" size="sm" onClick={() => onCancel(opener)}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
