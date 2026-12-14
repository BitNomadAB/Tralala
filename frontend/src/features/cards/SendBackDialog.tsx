import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, FieldMessage, Textarea } from "@/components/ui/input";
import type { Card } from "@/lib/types";
import { REASON_REQUIRED, RETURN_REASON_MAX } from "./sendBack";
import { useTicketReturn } from "./useTicketReturn";

/**
 * "Send back": asks why before the work goes back. The reason is required, so a blank one is
 * never sent; the person is told under the field instead. "Send back" sends the reason and the
 * version the view holds; once the server took it, `onSent` runs (the Ticket is then in
 * `firstColumn`). A refusal stays in the dialog as the server said it: about the reason under the
 * field, anything else (the Ticket left the review column, someone changed it) above the buttons.
 * `onCloseAutoFocus` lets the view put the focus elsewhere once the button that opened it is gone.
 */
export function SendBackDialog({
  boardId,
  loopId,
  card,
  reviewColumn,
  firstColumn,
  refresh,
  onSent,
  onClose,
  onCloseAutoFocus,
}: {
  boardId: string;
  loopId: string;
  card: Card;
  reviewColumn: string;
  firstColumn: string;
  refresh: () => void;
  onSent: () => void;
  onClose: () => void;
  onCloseAutoFocus: (event: Event) => void;
}) {
  const [reason, setReason] = useState("");
  const [blank, setBlank] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const work = useTicketReturn({ boardId, loopId, card, refresh });
  const refusal = work.refusal;
  const fieldError = blank ? REASON_REQUIRED : refusal?.aboutReason ? refusal.message : null;
  const otherError = refusal && !refusal.aboutReason ? refusal.message : null;

  async function submit() {
    const text = reason.trim();
    if (!text) {
      setBlank(true);
      field.current?.focus();
      return;
    }
    if (await work.send(text)) onSent();
  }

  return (
    <Dialog open onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <DialogContent
        title="Send the work back"
        description={`The Ticket goes from ${reviewColumn} back to ${firstColumn}, and your reason becomes a comment on it.`}
        onOpenAutoFocus={(event) => {
          // The reason is what the dialog asks for, so its field takes the focus, not Close.
          event.preventDefault();
          field.current?.focus();
        }}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <form
          className="flex flex-col gap-3"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <Field label="Why is it sent back?" htmlFor="send-back-reason" error={fieldError}>
            <Textarea
              id="send-back-reason"
              ref={field}
              rows={4}
              required
              value={reason}
              maxLength={RETURN_REASON_MAX}
              onChange={(event) => {
                setReason(event.target.value);
                if (event.target.value.trim()) setBlank(false);
              }}
            />
          </Field>
          {otherError ? (
            <div role="alert">
              <FieldMessage id="send-back-refusal">{otherError}</FieldMessage>
            </div>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" type="button" onClick={onClose}>
              Keep it here
            </Button>
            <HeldButton type="submit" held={work.pending}>
              {work.pending ? "Sending back…" : "Send back"}
            </HeldButton>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
