import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  dayEnd,
  dayStart,
  parseSelection,
  selectionParams,
  serverFilters,
} from "@/features/settings/logSelection";
import { logRows, logServer } from "./msw/log";
import { server } from "./msw/server";
import { addressQuery, renderLogPage } from "./renderLogPage";

/** The page over `count` rows at `address`; `log` records what it asked. */
async function openLog(address = "/settings/log", count = 120) {
  const log = logServer(logRows(count));
  server.use(...log.handlers);
  const user = renderLogPage(address);
  await screen.findByRole("table", { name: "The installation's log" });
  return { log, user };
}

/** The last request's value of `name`. */
function sent(log: ReturnType<typeof logServer>, name: string): string | null {
  return log.state.queries.at(-1)?.get(name) ?? null;
}

describe("the log's filters", () => {
  it("searches the free text once the typing pauses, from the first page", async () => {
    const { log, user } = await openLog("/settings/log?page=2");
    expect(sent(log, "offset")).toBe("50");
    const asked = log.state.queries.length;

    await user.type(screen.getByLabelText("Search"), "req-42");
    // One request for the whole word, not one per key press.
    await waitFor(() => expect(sent(log, "q")).toBe("req-42"));
    expect(log.state.queries).toHaveLength(asked + 1);
    expect(sent(log, "offset")).toBe("0");
    expect(addressQuery()).toBe("q=req-42");
  });

  it("sends the days from and to as moments that take in the whole day", async () => {
    const { log } = await openLog();
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-01" } });
    await waitFor(() => expect(sent(log, "from")).toBe(dayStart("2026-11-01")));
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-11-30" } });
    await waitFor(() => expect(sent(log, "to")).toBe(dayEnd("2026-11-30")));
    expect(addressQuery()).toBe("from=2026-11-01&to=2026-11-30");
  });

  it("filters by outcome", async () => {
    const { log, user } = await openLog("/settings/log?page=3");
    const outcome = screen.getByLabelText("Outcome");
    expect(
      Array.from(outcome.querySelectorAll("option")).map((option) => option.textContent),
    ).toEqual(["All", "Errors", "Refused", "OK"]);

    await user.selectOptions(outcome, "Refused");
    await waitFor(() => expect(sent(log, "outcome")).toBe("refused"));
    expect(sent(log, "offset")).toBe("0");
    expect(addressQuery()).toBe("outcome=refused");

    await user.selectOptions(outcome, "All");
    await waitFor(() => expect(sent(log, "outcome")).toBeNull());
    expect(addressQuery()).toBe("");
  });

  it("filters by an HTTP code, and only by one", async () => {
    const { log, user } = await openLog();
    const code = screen.getByLabelText("HTTP code");

    await user.type(code, "50x");
    expect(await screen.findByText("Enter a code from 100 to 599.")).toBeInTheDocument();
    expect(code).toHaveAttribute("aria-invalid", "true");

    await user.clear(code);
    await user.type(code, "503");
    await waitFor(() => expect(sent(log, "status")).toBe("503"));
    expect(code).not.toHaveAttribute("aria-invalid");
    expect(addressQuery()).toBe("status=503");
  });

  it("opens the selection an address names, every filter and the order with it", async () => {
    const { log } = await openLog(
      "/settings/log?q=req-7&from=2026-11-01&to=2026-11-30&outcome=error&status=500&sort=status&order=asc&page=2",
    );
    const params = log.state.queries[0];
    expect(params?.get("q")).toBe("req-7");
    expect(params?.get("from")).toBe(dayStart("2026-11-01"));
    expect(params?.get("to")).toBe(dayEnd("2026-11-30"));
    expect(params?.get("outcome")).toBe("error");
    expect(params?.get("status")).toBe("500");
    expect(params?.get("sort")).toBe("status");
    expect(params?.get("order")).toBe("asc");
    expect(params?.get("offset")).toBe("50");
    expect(log.state.queries).toHaveLength(1);

    expect(screen.getByLabelText("Search")).toHaveValue("req-7");
    expect(screen.getByLabelText("From")).toHaveValue("2026-11-01");
    expect(screen.getByLabelText("To")).toHaveValue("2026-11-30");
    expect(screen.getByLabelText("Outcome")).toHaveValue("error");
    expect(screen.getByLabelText("HTTP code")).toHaveValue("500");
  });

  it("clears every filter at once", async () => {
    const { log, user } = await openLog("/settings/log?q=boom&outcome=error&sort=status");
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(addressQuery()).toBe("sort=status"));
    expect(screen.getByLabelText("Search")).toHaveValue("");
    expect(sent(log, "q")).toBeNull();
    expect(screen.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
  });

  it("says when no row matches", async () => {
    server.use(...logServer([]).handlers);
    renderLogPage("/settings/log?q=nothing-like-this");
    expect(await screen.findByText("No rows match")).toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toHaveValue("nothing-like-this");
  });
});

describe("the log's address", () => {
  it("drops what it spells wrong and names only what is set", () => {
    const selection = parseSelection(
      new URLSearchParams(
        "q=%20a%20b&from=2026-02-30&to=yesterday&outcome=fine&status=999&sort=size&order=up&page=-1",
      ),
    );
    expect(selection.filters).toEqual({ q: " a b", from: "", to: "", outcome: "", status: "" });
    expect(selection.sort).toBe("ts");
    expect(selection.order).toBe("desc");
    expect(selection.page).toBe(1);
    expect(selectionParams(selection).toString()).toBe("q=+a+b");
    // The server gets the text without its edges, and nothing for what is not set.
    expect(serverFilters(selection.filters)).toEqual({
      from: undefined,
      to: undefined,
      outcome: undefined,
      status: undefined,
      q: "a b",
    });
  });

  it("takes a day in the reader's own time zone, from its first to its last moment", () => {
    expect(dayStart("2026-11-01")).toBe(new Date(2026, 10, 1).toISOString());
    expect(new Date(dayEnd("2026-11-30")).getTime()).toBe(new Date(2026, 11, 1).getTime() - 1);
  });
});
