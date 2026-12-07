import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Textarea } from "@/components/ui/input";
import { SkeletonLine, SkeletonRows, WhenAnswered } from "@/components/ui/placeholder";
import { Section } from "@/components/ui/section";
import { Segmented } from "@/components/ui/segmented";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { renderMarkdown } from "@/lib/markdown";
import { keys, useLoopNotes } from "@/lib/queries";
import type { Loop } from "@/lib/types";

const NOTE_VIEWS = [
  { value: "you", label: "For you" },
  { value: "ai", label: "For AI" },
] as const;

/** The shapes of the Notes tab while its notes load: the list and the box under it. */
function NotesShape({ withBox }: { withBox: boolean }) {
  return (
    <>
      <SkeletonRows count={3} />
      {withBox ? <SkeletonLine className="mt-3 h-20" /> : null}
    </>
  );
}

/**
 * The Notes tab: the Loop's log of notes, oldest first, and a box for a person to add one. A note
 * added is announced and the focus is back in the emptied box, ready for the next one. The list and
 * the box come together once the notes have answered, so a list arriving late never pushes the box
 * down under a person who has started typing.
 */
export function LoopNotesPanel({
  boardId,
  loop,
  readOnly,
}: {
  boardId: string;
  loop: Loop;
  readOnly: boolean;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const announce = useAnnounce();
  const notes = useLoopNotes(boardId, loop.id);
  const [draft, setDraft] = useState("");
  const [viewMode, setViewMode] = useState<"you" | "ai">("you");
  const boxId = useId();
  const box = useRef<HTMLTextAreaElement>(null);

  const add = useMutation({
    mutationFn: () => api.addNote(boardId, loop.id, draft.trim()),
    onSuccess: () => {
      setDraft("");
      void queryClient.invalidateQueries({ queryKey: keys.notes(boardId, loop.id) });
      announce("Note added");
      // The button turns unavailable with the box empty, so the focus goes back into the box.
      box.current?.focus();
    },
    onError: (error) => {
      toast.push({
        title: "Could not add the note",
        description: describeError(error),
        variant: "error",
      });
    },
  });

  const list = notes.data?.notes ?? [];
  const hasDual = list.some((note) => Boolean(note.human_content));
  return (
    <Section
      title="Notes"
      count={notes.data ? list.length : undefined}
      level={2}
      trailing={
        hasDual ? (
          <Segmented
            label="Notes view"
            value={viewMode}
            options={NOTE_VIEWS}
            onChange={setViewMode}
          />
        ) : undefined
      }
      className="max-w-3xl"
    >
      <p className="mb-3 text-sm text-[var(--muted-foreground)]">
        What belongs to the Loop and to no single Ticket: the baseline, the checks, a merge, a
        deploy, what is still open.
      </p>
      <WhenAnswered queries={[notes]} what="the notes" shape={<NotesShape withBox={!readOnly} />}>
        {() => (
          <>
            {notes.error && !notes.data ? (
              <p role="alert" className="text-sm text-[var(--destructive)]">
                {describeError(notes.error, "The notes could not be read.")}
              </p>
            ) : list.length === 0 ? (
              <p className="rounded-lg border border-dashed border-[var(--border)] p-3 text-xs text-[var(--muted-foreground)]">
                No notes yet.
              </p>
            ) : null}
            <ol aria-label="Notes" className="flex flex-col gap-2">
              {list.map((note) => (
                <li
                  key={note.id}
                  className="rounded-lg border border-[var(--border)] bg-[var(--surface-raised)] p-2.5"
                >
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {note.author_name}
                    {note.author_actor_type === "agent" ? " (agent)" : ""} ·{" "}
                    <time dateTime={note.created_at}>
                      {new Date(note.created_at).toLocaleString()}
                    </time>
                  </p>
                  <div className="mt-1 text-sm">
                    {renderMarkdown(
                      viewMode === "ai" ? note.content : (note.human_content ?? note.content),
                      { headingLevel: 3 },
                    )}
                  </div>
                </li>
              ))}
            </ol>
            {readOnly ? null : (
              <form
                className="mt-3 flex flex-col gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (draft.trim()) add.mutate();
                }}
              >
                <Field label="New note" htmlFor={boxId}>
                  <Textarea
                    id={boxId}
                    ref={box}
                    value={draft}
                    maxLength={20000}
                    onChange={(event) => setDraft(event.target.value)}
                    placeholder="Markdown"
                  />
                </Field>
                <div className="flex justify-end">
                  <HeldButton type="submit" size="sm" held={add.isPending} disabled={!draft.trim()}>
                    Add note
                  </HeldButton>
                </div>
              </form>
            )}
          </>
        )}
      </WhenAnswered>
    </Section>
  );
}
