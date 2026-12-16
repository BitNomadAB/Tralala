import { describe, expect, it } from "vitest";
import { apiPath } from "./msw/envelope";
import { requireAllAnswered } from "./unanswered";

describe("a request no handler answers", () => {
  it("fails its fetch and then the test, naming the request", async () => {
    const url = new URL(apiPath("/no-handler-answers-this"), window.location.href).href;

    await expect(fetch(url)).rejects.toThrow();

    // The check `src/tests/setup.ts` runs after every test; calling it here also empties the list,
    // so this test itself ends clean.
    expect(() => {
      requireAllAnswered();
    }).toThrow(`No handler answered GET ${url}; the test needs one for each.`);
    expect(() => {
      requireAllAnswered();
    }).not.toThrow();
  });
});
