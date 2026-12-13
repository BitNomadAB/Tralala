import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { HeldButton } from "@/components/ui/held-button";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys } from "@/lib/queries";
import type { Loop, QaCycle } from "@/lib/types";
import { NO_SCENARIOS, qaRefusal } from "./qaRefusal";
import { recordedResults, type ResultStatus } from "./qaResults";
import { QaScenarioResults } from "./QaScenarioResults";

interface CycleProps {
  boardId: string;
  loop: Loop;
  isHuman: boolean;
  /** The dialog's optional note, recorded with the decision. */
  note: string;
  onChanged: () => void;
}

/**
 * "2. Quality assurance" of the completion dialog: the cycle's scenarios with the result a person
 * records for each, waivers for those that do not apply, and the person's decision on QA.
 *
 * The dialog draws it once the QA cycle has answered (`LoopCompletionDialog`), so the decision is
 * always for the cycle on screen: `cycle` is the cycle read, undefined when it could not be read,
 * and then the section says so and offers no decision, since there is no cycle to bind it to.
 */
export function QaDecision({
  qa,
  cycle,
  cycleError,
  ...props
}: CycleProps & {
  qa: NonNullable<Loop["qa"]>;
  cycle: QaCycle | undefined;
  /** Why the cycle could not be read. */
  cycleError: Error | null;
}) {
  return (
    <section className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-medium">2. Quality assurance</h2>
        <Badge tone={qa.status === "accepted" ? "success" : "warning"}>
          cycle {qa.cycle_number} · {(cycle?.status ?? qa.status).replaceAll("_", " ")}
        </Badge>
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">
        Record the test results, then accept QA to close the Loop. Reject QA to end this round.
      </p>
      {cycle?.id === qa.cycle_id ? (
        <CycleDecision {...props} cycle={cycle} />
      ) : (
        <p role="alert" className="m-0 text-xs text-[var(--destructive)]">
          {describeError(cycleError, "The QA cycle could not be read.")}
        </p>
      )}
    </section>
  );
}

/**
 * The scenarios, the waiver and the decision on one cycle. A decision the server will refuse is
 * not left to a toast. A cycle without scenarios can never be accepted, so Accept QA and complete
 * is held and the sentence beside the scenarios says why and names the way to close the Loop
 * without them. A refusal for unresolved scenarios is listed in the section, one line a scenario,
 * and stays until the next attempt.
 */
function CycleDecision({
  boardId,
  loop,
  cycle,
  isHuman,
  note,
  onChanged,
}: CycleProps & { cycle: QaCycle }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [draftResults, setDraftResults] = useState(() => new Map<string, ResultStatus>());
  const [notApplicable, setNotApplicable] = useState<string[]>([]);
  const [refusal, setRefusal] = useState<string[] | null>(null);
  const reasonId = useId();

  const scenarios = useMemo(() => {
    const instructions = cycle.human_instructions as
      { scenarios?: { id: string; title: string }[] } | undefined;
    return instructions?.scenarios ?? [];
  }, [cycle]);
  const saved = recordedResults(cycle);
  const unsaved = draftResults.size;
  const waived = scenarios.filter(({ id }) => saved.get(id) === "not_applicable");
  const unresolved = scenarios.filter(
    ({ id }) =>
      saved.get(id) !== "passed" &&
      !(saved.get(id) === "not_applicable" && notApplicable.includes(id)),
  );
  const reason =
    scenarios.length === 0
      ? NO_SCENARIOS
      : unsaved
        ? "Record your changes before accepting QA."
        : unresolved.length
          ? "Record a passing result or approve an exemption for each remaining scenario."
          : null;

  const submitResults = useMutation({
    mutationFn: () =>
      api.submitQaResults(boardId, loop.id, {
        cycle_id: cycle.id,
        results: [...draftResults].map(([scenarioId, status]) => ({
          scenario_id: scenarioId,
          status,
          reason: status === "not_applicable" ? "Not applicable" : "",
          evidence: "",
        })),
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(keys.qa(boardId, loop.id), updated);
      setDraftResults(new Map());
      setNotApplicable([]);
      setRefusal(null);
      onChanged();
      toast.push({ title: "QA results recorded", variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not record results",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const decide = useMutation({
    mutationFn: (decision: "accepted" | "rejected") =>
      api.decideQa(boardId, loop.id, {
        version: loop.version,
        cycle_id: cycle.id,
        decision,
        not_applicable_approvals: waived
          .map(({ id }) => id)
          .filter((id) => notApplicable.includes(id)),
        note,
      }),
    onMutate: () => {
      setRefusal(null);
    },
    onSuccess: () => {
      onChanged();
      toast.push({ title: "QA decision recorded", variant: "success" });
    },
    onError: (error) => {
      const titles = new Map(scenarios.map((scenario) => [scenario.id, scenario.title]));
      const lines = qaRefusal(error, titles);
      setRefusal(lines);
      toast.push({
        title: "Could not record the decision",
        description:
          lines.length === 1
            ? (lines[0] ?? "")
            : `${String(lines.length)} scenarios are unresolved; the dialog lists them.`,
        variant: "error",
      });
    },
  });

  return (
    <>
      {scenarios.length > 0 ? (
        <p role="status" className="text-sm font-medium">
          {scenarios.length - unresolved.length} of {scenarios.length} scenarios resolved
          {unsaved > 0 ? " · " + String(unsaved) + " unsaved" : null}
        </p>
      ) : null}
      <QaScenarioResults
        scenarios={scenarios}
        pending={decide.isPending || submitResults.isPending}
        results={new Map([...saved, ...draftResults])}
        onResultChange={(id, value) => {
          setRefusal(null);
          setNotApplicable((ids) => ids.filter((entry) => entry !== id));
          setDraftResults((current) => {
            const next = new Map(current);
            if (value && value !== saved.get(id)) next.set(id, value);
            else next.delete(id);
            return next;
          });
        }}
      />
      {waived.map(({ id, title }) => (
        <label key={id} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={notApplicable.includes(id)}
            disabled={!isHuman || unsaved > 0 || decide.isPending}
            onChange={(event) =>
              setNotApplicable(
                event.target.checked
                  ? [...notApplicable, id]
                  : notApplicable.filter((entry) => entry !== id),
              )
            }
          />
          Approve as not applicable · {title} ({id})
        </label>
      ))}
      {reason ? (
        <p id={reasonId} className="m-0 text-sm text-[var(--warning)]">
          {reason}
        </p>
      ) : null}
      {refusal ? (
        <div
          role="alert"
          className="grid gap-1 rounded-lg border border-[var(--destructive)] p-2 text-xs"
        >
          <p className="m-0 font-medium">QA was not accepted:</p>
          <ul className="m-0 grid list-disc gap-0.5 pl-4">
            {refusal.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <HeldButton
          variant="outline"
          held={submitResults.isPending || decide.isPending}
          disabled={draftResults.size === 0}
          onClick={() => submitResults.mutate()}
        >
          Record results
        </HeldButton>
        <HeldButton
          variant="outline"
          held={decide.isPending || submitResults.isPending}
          disabled={!isHuman}
          onClick={() => decide.mutate("rejected")}
        >
          <XCircle size={14} /> Reject QA
        </HeldButton>
        <HeldButton
          held={decide.isPending || submitResults.isPending || reason !== null}
          reasonId={reason ? reasonId : undefined}
          disabled={!isHuman}
          onClick={() => decide.mutate("accepted")}
        >
          <CheckCircle2 size={14} /> Accept QA and complete
        </HeldButton>
      </div>
    </>
  );
}
