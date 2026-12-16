import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { PlanTicketView } from "@/lib/types";

function dependentPhasesText(phases: readonly number[]): string {
  return `Phases ${phases.join(", ")} depend on it: their work need not wait for it, and stays awaiting confirmation until a person confirms this.`;
}

/**
 * Lists human-only Tickets ready for confirmation in a Loop header, and offers a single atomic
 * "Confirm all ready (N)" action when multiple ready human Tickets wait together.
 */
export function HumanActionsBanner({
  boardId,
  loopId,
  items,
  canConfirm,
  onChanged,
}: {
  boardId: string;
  loopId: string;
  items: readonly PlanTicketView[];
  canConfirm: boolean;
  onChanged: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const confirmAll = useMutation({
    mutationFn: () => api.confirmAllHumanTickets(boardId, loopId),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: keys.readiness(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.loop(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.loopCardsPrefix(boardId, loopId) });
      void queryClient.invalidateQueries({ queryKey: keys.loopSummaries(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.waitingLoops });
      onChanged();
      toast.push({
        title: `Confirmed ${result.confirmed_count} human ${result.confirmed_count === 1 ? "Ticket" : "Tickets"}`,
        variant: "success",
      });
    },
    onError: (error) => {
      toast.push({
        title: "Could not confirm human Tickets",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  if (items.length === 0) return null;

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <ul className="flex flex-col gap-1 text-xs text-[var(--warning)]">
          {items.map((item) => (
            <li key={item.id} className="inline-flex items-center gap-1">
              <AlertTriangle size={12} aria-hidden="true" />
              <span>
                <strong>{item.key}</strong> {item.title} — human action required.
                {item.downstream_phase_numbers.length > 0
                  ? ` ${dependentPhasesText(item.downstream_phase_numbers)}`
                  : ""}
              </span>
            </li>
          ))}
        </ul>
        {canConfirm && items.length > 1 ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={confirmAll.isPending}
            onClick={() => confirmAll.mutate()}
          >
            {confirmAll.isPending ? "Confirming…" : `Confirm all ready (${items.length})`}
          </Button>
        ) : null}
      </div>
    </div>
  );
}
