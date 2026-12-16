import type { Board, LoopSummary, PersonAction, WaitingLoop, WaitingLoops } from "@/lib/types";

/**
 * The action the server's rule (`agent_tools_loops.person_action`) gives a summary, as test data:
 * a Loop waits for a person's decision only when its summary waits on a person.
 */
export function serverAction(loop: LoopSummary): PersonAction | null {
  if (loop.waiting_on !== "person") return null;
  switch (loop.stage) {
    case "analysis_review":
      return "approve_analysis";
    case "planning":
    case "roadmap_review":
      return "approve_roadmap";
    case "awaiting_qa":
      return "review_qa";
    case "ready":
    case "in_progress":
      return deliveryAction(loop);
    default:
      return null;
  }
}

function deliveryAction(loop: LoopSummary): PersonAction | null {
  const counts = loop.tickets;
  const personTasks = counts.needs_person - counts.needs_input;
  if (counts.needs_input > 0) return "clear_wait";
  if (counts.ready > personTasks) return null;
  if (personTasks > 0) return "confirm_ticket";
  if (counts.blocked > 0) return null;
  return loop.without_plan ? "close_loop" : "accept_work";
}

/** Whether the server's `review_calls` calls a person to the Loop's Decisions tab. */
function reviewCalls(loop: LoopSummary, board: Board): boolean {
  const counts = loop.poc_decisions;
  if (board.workflow_mode === "fasttrack") return counts.missing_open > 0;
  return counts.due > 0 || counts.missing_open > 0;
}

function finished(loop: LoopSummary): boolean {
  return loop.stage === "completed" || loop.stage === "cancelled";
}

/**
 * `GET /loops/waiting` over the boards given and each board's summaries, as the server answers
 * it: only the boards in use, the `unreadable` ones named and counting nothing.
 */
export function waitingAnswer(
  boards: readonly Board[],
  summaries: Readonly<Record<string, LoopSummary[]>>,
  unreadable: readonly string[] = [],
): WaitingLoops {
  const answer: WaitingLoops = { items: [], total: 0, boards: [], unreadable: [] };
  for (const board of boards) {
    if (board.status !== "active") continue;
    if (unreadable.includes(board.id)) {
      answer.unreadable.push(board.id);
      continue;
    }
    const open = (summaries[board.id] ?? []).filter((loop) => !finished(loop));
    const row = (loop: LoopSummary, kind: WaitingLoop["kind"], action: WaitingLoop["action"]) => ({
      board_id: board.id,
      board_name: board.name,
      workflow_mode: board.workflow_mode,
      kind,
      action,
      loop,
    });
    let waiting = 0;
    for (const loop of open) {
      const action = loop.person_action;
      if (action) {
        waiting += 1;
        answer.items.push(row(loop, "next", action));
      }
      if (reviewCalls(loop, board)) answer.items.push(row(loop, "poc", "review_decisions"));
    }
    answer.boards.push({ board_id: board.id, open: open.length, waiting });
  }
  answer.total = answer.items.length;
  return answer;
}
