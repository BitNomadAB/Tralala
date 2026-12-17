import { http } from "msw";
import { describe, expect, it } from "vitest";
import type { LoopOverview, LoopOverviewDocument } from "@/lib/types";
import { loopTools } from "@/webmcp/tools";
import { apiPath, ok, requestPath } from "./msw/envelope";
import { BOARD_ID, LOOP_ID, LOOP_PATH } from "./msw/loops";
import { server } from "./msw/server";

const EMPTY_DOCUMENT: LoopOverviewDocument = {
  state: "empty",
  revision_id: null,
  revision_number: null,
  approved_revision_number: null,
  characters: 0,
  lines: 0,
  provenance: {},
  stale_reasons: [],
};

/** The overview as the server answers it for `read_loop` and for the browser alike. */
const OVERVIEW: LoopOverview = {
  board: { id: BOARD_ID, workflow_mode: "strict", default_execution_policy: "analysis_gate" },
  loop: {
    id: LOOP_ID,
    key: "SES-1",
    name: "Session expiry",
    goal: "Sessions end on time.",
    stage: "in_progress",
    execution_policy: "gated",
    version: 4,
  },
  execution_allowed: true,
  blocked_reason: null,
  decision_link: null,
  documents: {
    info: { ...EMPTY_DOCUMENT, state: "approved", revision_id: "i1", revision_number: 1 },
    analysis_ai: EMPTY_DOCUMENT,
    analysis: EMPTY_DOCUMENT,
    roadmap_ai: EMPTY_DOCUMENT,
    roadmap: EMPTY_DOCUMENT,
  },
  phases: [{ id: "p1", number: 1, name: "Expire", state: "active", tickets: 2, completed: 1 }],
  columns: [
    { id: "todo", name: "Todo", tickets: 1 },
    { id: "done", name: "Done", tickets: 1 },
  ],
  ticket_count: 2,
  unplanned_tickets: [],
  notes: [],
  note_count: 0,
  stops: { lines: ["Deleting data"], is_default: false },
  work_instruction: { mode: "default", name: null, text: "Work on a branch.", is_default: true },
  poc_decisions: { open: 0, built_on_open: 0, missing_open: 0, due: 0, answered: 0 },
  next_step: "Read a document with read_document.",
};

function overviewTool() {
  const tool = loopTools({
    boardId: BOARD_ID,
    loopId: LOOP_ID,
    loopName: "Session expiry",
    onOpenCard: () => undefined,
  }).find((candidate) => candidate.name === "get_loop_overview");
  if (!tool) throw new Error("get_loop_overview is not among the Loop's tools");
  return tool;
}

describe("get_loop_overview", () => {
  it("reads the server's overview in one request and returns it as the server answered", async () => {
    server.use(http.get(apiPath(`${LOOP_PATH}/overview`), () => ok(OVERVIEW)));
    const seen: string[] = [];
    const record = ({ request }: { request: Request }) => {
      seen.push(`${request.method} ${requestPath(request)}`);
    };
    server.events.on("request:start", record);
    try {
      const answer = await overviewTool().execute({});
      expect(answer).toEqual(OVERVIEW);
      expect(seen).toEqual([`GET ${LOOP_PATH}/overview`]);
    } finally {
      server.events.removeListener("request:start", record);
    }
  });

  it("is registered only for an actor who may read Loops", () => {
    expect(overviewTool().requiredScope).toBe("loops:read");
  });
});
