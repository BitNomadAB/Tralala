import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Section } from "@/components/ui/section";
import type { Discussion } from "@/lib/types";
import { DiscussionRows } from "./DiscussionRows";
import { boardDiscussionPath } from "./discussionRules";
import { PrivateThreadDialog } from "./PrivateThreadDialog";
import {
  NO_PRIVATE_THREAD,
  OPEN_PRIVATE_THREAD,
  PRIVATE_THREADS,
  privateThreadRow,
} from "./privateThreadRules";

/**
 * Under a question (a thread on the board itself that is not private): the private threads opened
 * out of it, oldest first as its detail lists them, each a row that opens the thread and says Open
 * or Closed, the members' names and the last activity; one plain line while there is none. "Open
 * a private thread" opens the dialog; the section is drawn once the question's detail has come, so
 * the button is never offered before it.
 */
export function PrivateThreads({
  boardId,
  question,
  level,
}: {
  boardId: string;
  question: Discussion;
  level: 2 | 3;
}) {
  const navigate = useNavigate();
  const [opening, setOpening] = useState(false);
  const rows = question.private_threads.map(privateThreadRow);
  return (
    <Section
      title={PRIVATE_THREADS}
      count={rows.length}
      size="lg"
      level={level}
      className="mb-7"
      trailing={
        <Button size="sm" variant="secondary" onClick={() => setOpening(true)}>
          <Plus size={15} aria-hidden="true" /> {OPEN_PRIVATE_THREAD}
        </Button>
      }
    >
      {rows.length === 0 ? (
        <EmptyState className="card-surface px-4 py-3.5" message={NO_PRIVATE_THREAD} />
      ) : (
        <DiscussionRows
          rows={rows}
          label={PRIVATE_THREADS}
          hrefFor={(row) => boardDiscussionPath(boardId, row.id)}
        />
      )}
      <PrivateThreadDialog
        key={opening ? "open" : "closed"}
        open={opening}
        boardId={boardId}
        question={question}
        onClose={() => setOpening(false)}
        onCreated={(id) => {
          setOpening(false);
          void navigate(boardDiscussionPath(boardId, id));
        }}
      />
    </Section>
  );
}
