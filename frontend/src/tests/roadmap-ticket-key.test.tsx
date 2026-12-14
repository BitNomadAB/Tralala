import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RoadmapPhases } from "@/features/loops/RoadmapPhases";
import type { ReviewTicket } from "@/features/loops/roadmapPlan";

const TICKET: ReviewTicket = {
  id: "t1",
  key: "SES-1-PH01-001",
  title: "Confirm the address",
  summary: "",
  objective: "Store whether an address was confirmed",
  needsPerson: false,
  workplace: "codebase",
  waitingFor: "nothing",
  waitingReason: "",
  acceptanceCriteria: [],
  face: null,
};

describe("a RoadMap Phase's Ticket row", () => {
  it("shows the Ticket key as the Kanban card does: bold, in the text's own colour", () => {
    render(
      <RoadmapPhases
        phases={[{ id: "p1", number: 1, name: "Mail", objective: "", tickets: [TICKET] }]}
      />,
    );
    expect(screen.getByText("SES-1-PH01-001")).toHaveClass(
      "font-mono",
      "font-semibold",
      "text-[var(--foreground)]",
    );
  });
});
