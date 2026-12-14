import { describe, expect, it } from "vitest";
import { mayClose } from "@/features/discussions/closingRules";
import { stateOf } from "@/features/discussions/discussionRules";
import {
  keyCandidates,
  mayHavePrivateThreads,
  membersLine,
  openBlocked,
  privateRefusal,
  privateThreadRow,
} from "@/features/discussions/privateThreadRules";
import { ApiError } from "@/lib/api";
import { boardThread } from "./msw/boardDiscussions";
import { discussion } from "./msw/discussions";
import { credential, MEMBERS, privateSummary, privateThread } from "./msw/privateThreads";

const NOW = Date.parse("2026-11-08T12:00:00Z");

function refused(code: string, details?: unknown) {
  return new ApiError("Refused", { code, status: 409, details });
}

describe("private thread rules", () => {
  it("names who takes part with their kind in words", () => {
    expect(membersLine(MEMBERS)).toBe(
      "Ada Member (person), Grace Hopper (person), codex-desktop (key), Coordinator (agent)",
    );
  });

  it("lets only a question on the board that is not private have private threads", () => {
    expect(mayHavePrivateThreads(boardThread())).toBe(true);
    expect(mayHavePrivateThreads(discussion())).toBe(false);
    expect(mayHavePrivateThreads(privateThread())).toBe(false);
  });

  it("reads a private thread under its question as a row: Open or Closed, who opened it, when", () => {
    const summary = privateSummary("p-1", "Between us", {
      state: "closed",
      created_by_name: "codex-desktop",
      created_by_type: "key",
      reply_count: 2,
    });
    const row = privateThreadRow(summary);
    expect(row.mark.word).toBe("Closed");
    expect(row).toMatchObject({
      id: "p-1",
      threadId: "p-1",
      title: "Between us",
      openedBy: { name: "codex-desktop", kind: "key" },
      openedAt: summary.created_at,
      replies: 2,
    });
    expect(privateThreadRow(privateSummary("p-2", "Open one")).mark.word).toBe("Open");
  });

  it("offers the person's live keys, then the keys that wrote in the question, never its agents", () => {
    const question = discussion();
    const found = keyCandidates(
      question,
      [
        credential(),
        credential({ actor_id: "revoked", revoked_at: "2026-11-01T00:00:00Z" }),
        credential({ actor_id: "expired", expires_at: "2026-11-08T11:00:00Z" }),
        credential({
          actor_id: "later",
          actor_name: null,
          name: "Later",
          expires_at: "2027-01-01T00:00:00Z",
        }),
      ],
      NOW,
    );
    expect(found.map((candidate) => [candidate.id, candidate.name, candidate.detail])).toEqual([
      ["key-actor-mine", "Ada's laptop", "yours"],
      ["later", "Later", "yours"],
    ]);
  });

  it("adds the keys the route reaches, once each, with the first board they work with", () => {
    const question = boardThread({
      route_keys: [
        { actor_id: "key-actor-mine", name: "Ada's laptop", boards: ["Shop"] },
        { actor_id: "route", name: "shop-agent", boards: ["Billing", "Shop"] },
      ],
    });
    const found = keyCandidates(question, [credential()], NOW);
    expect(found.map((candidate) => [candidate.id, candidate.detail])).toEqual([
      ["key-actor-mine", "yours"],
      ["route", "works with Billing"],
    ]);
  });

  it("says why the dialog cannot open the thread yet", () => {
    expect(openBlocked({ pending: false, loaded: false, chosen: 1 })).toBe(
      "The participants have not come yet.",
    );
    expect(openBlocked({ pending: false, loaded: true, chosen: 0 })).toBe(
      "Choose at least one participant besides yourself.",
    );
    expect(openBlocked({ pending: false, loaded: true, chosen: 13 })).toBe(
      "Choose at most 12 participants.",
    );
    expect(openBlocked({ pending: false, loaded: true, chosen: 12 })).toBeNull();
  });

  it("says the server's refusals in plain words", () => {
    const named = [{ kind: "key" as const, id: "k-1", name: "codex-desktop" }];
    expect(privateRefusal(refused("participant_unknown", { kind: "key", id: "k-1" }), named)).toBe(
      "codex-desktop can no longer take part. Leave them out and try again.",
    );
    expect(privateRefusal(refused("participant_unknown", { id: "gone" }), named)).toBe(
      "A participant can no longer take part. Leave them out and try again.",
    );
    expect(privateRefusal(refused("not_in_question"), named)).toBe(
      "You cannot open a private thread out of this question.",
    );
    expect(privateRefusal(refused("parent_private"), named)).toBe(
      "A private thread cannot be opened out of another private thread. Open it out of the question.",
    );
    expect(privateRefusal(new Error("network"), named)).toBe("Could not open the private thread.");
  });

  it("lets any signed-in person close a private thread, and says when its silence closed it", () => {
    expect(mayClose(privateThread({ opened_by_me: false }))).toBe(true);
    expect(mayClose(boardThread({ opened_by_me: false }))).toBe(false);
    const silent = privateThread({ status: "closed", state: "closed", closed_by_silence: true });
    expect(stateOf(silent).word).toBe("Closed after seven days without activity");
    expect(stateOf(privateThread({ status: "closed", state: "closed" })).word).toBe("Closed");
  });
});
