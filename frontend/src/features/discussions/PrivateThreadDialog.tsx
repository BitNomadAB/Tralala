import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { CheckChip } from "@/components/ui/chip";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { ReasonButton } from "@/components/ui/reason-button";
import { useFieldErrors } from "@/components/ui/useFieldErrors";
import { describeError } from "@/lib/describeError";
import { fieldProblems, problemAt } from "@/lib/fieldProblems";
import type { Discussion } from "@/lib/types";
import { NO_QUESTION, NO_TITLE } from "./boardDiscussionRules";
import { TITLE_HINT, TITLE_MAX } from "./discussionRowRules";
import {
  candidateKey,
  OPEN_PRIVATE_SUBMIT,
  OPEN_PRIVATE_THREAD,
  openBlocked,
  PARTICIPANT_GROUPS,
  PRIVATE_SENTENCE,
  privateRefusal,
  type Candidate,
} from "./privateThreadRules";
import {
  useOpenPrivateThread,
  usePrivateCandidates,
  type CandidateGroup,
} from "./usePrivateThread";

const LEGEND = "mb-2 text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]";

/**
 * "Open a private thread" out of the question: a title and the question, both required, and the
 * participants as checkable chips in three labelled groups (Agents, People, Keys), none chosen to
 * begin with. The one who opens it always takes part, so at least one other participant is needed,
 * and "Open private thread" says so until one is chosen. While the candidates load, their place
 * holds chips and says once what loads, and the button waits. A field left empty says so under it
 * and takes focus; a refusal of the server is said in plain words under the form. Afterwards the
 * new thread opens (`onCreated`). Mount it with a `key` per opening so it starts fresh.
 */
export function PrivateThreadDialog({
  open,
  boardId,
  question,
  onClose,
  onCreated,
}: {
  open: boolean;
  boardId: string;
  question: Discussion;
  onClose: () => void;
  onCreated: (discussionId: string) => void;
}) {
  const titleId = useId();
  const questionId = useId();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const errors = useFieldErrors();
  const { groups, loaded } = usePrivateCandidates(boardId, question, open);
  const create = useOpenPrivateThread(boardId, question.id, onCreated);
  const all = PARTICIPANT_GROUPS.flatMap(({ kind }) => groups[kind].candidates);
  const picked = all.filter((candidate) => chosen.has(candidateKey(candidate)));
  const reason = openBlocked({ pending: create.isPending, loaded, chosen: picked.length });
  const fields = { title: titleId, question: questionId };
  const refused = create.error ? fieldProblems(create.error, fields) : [];

  function toggle(candidate: Candidate, checked: boolean) {
    const next = new Set(chosen);
    if (checked) next.add(candidateKey(candidate));
    else next.delete(candidateKey(candidate));
    setChosen(next);
  }

  function submit() {
    const problems = [
      ...problemAt(titleId, title.trim() === "" ? NO_TITLE : null),
      ...problemAt(questionId, text.trim() === "" ? NO_QUESTION : null),
    ];
    if (errors.report(problems)) return;
    create.mutate(
      { title, question: text, chosen: picked },
      { onError: (error) => errors.report(fieldProblems(error, fields)) },
    );
  }

  const clearOnTyping = (id: string, value: string) => {
    if (value.trim() !== "" && errors.errorOf(id)) errors.set(id, null);
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent title={OPEN_PRIVATE_THREAD} description={PRIVATE_SENTENCE}>
        <form
          noValidate
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (reason === null) submit();
          }}
        >
          <Field label="Title" htmlFor={titleId} hint={TITLE_HINT} error={errors.errorOf(titleId)}>
            <Input
              id={titleId}
              required
              maxLength={TITLE_MAX}
              value={title}
              onChange={(event) => {
                setTitle(event.target.value);
                clearOnTyping(titleId, event.target.value);
              }}
            />
          </Field>
          <Field label="Question" htmlFor={questionId} error={errors.errorOf(questionId)}>
            <Textarea
              id={questionId}
              required
              maxLength={20000}
              value={text}
              onChange={(event) => {
                setText(event.target.value);
                clearOnTyping(questionId, event.target.value);
              }}
            />
          </Field>
          {loaded ? (
            PARTICIPANT_GROUPS.map((group) => (
              <ParticipantGroup
                key={group.kind}
                title={group.title}
                none={group.none}
                group={groups[group.kind]}
                chosen={chosen}
                onToggle={toggle}
              />
            ))
          ) : (
            <Placeholder what="the participants">
              <div data-shape="chips" className="flex flex-wrap gap-2">
                <SkeletonLine className="h-8 w-28 rounded-full" />
                <SkeletonLine className="h-8 w-36 rounded-full" />
                <SkeletonLine className="h-8 w-24 rounded-full" />
              </div>
            </Placeholder>
          )}
          {create.error && refused.length === 0 ? (
            <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
              {privateRefusal(create.error, all)}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <ReasonButton type="submit" disabledReason={reason}>
              {OPEN_PRIVATE_SUBMIT}
            </ReasonButton>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** One kind of participant as a labelled group of checkable chips, or why there is none. */
function ParticipantGroup({
  title,
  none,
  group,
  chosen,
  onToggle,
}: {
  title: string;
  none: string;
  group: CandidateGroup;
  chosen: ReadonlySet<string>;
  onToggle: (candidate: Candidate, checked: boolean) => void;
}) {
  return (
    <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
      <legend className={LEGEND}>{title}</legend>
      {group.error ? (
        <p role="alert" className="m-0 text-sm text-[var(--destructive)]">
          {describeError(group.error, `Could not read the ${title.toLowerCase()}.`)}
        </p>
      ) : group.candidates.length === 0 ? (
        <p className="m-0 text-sm text-[var(--muted-foreground)]">{none}</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {group.candidates.map((candidate) => (
            <CheckChip
              key={candidateKey(candidate)}
              checked={chosen.has(candidateKey(candidate))}
              onChange={(checked) => onToggle(candidate, checked)}
              label={candidate.name}
              detail={candidate.detail}
            />
          ))}
        </div>
      )}
    </fieldset>
  );
}
