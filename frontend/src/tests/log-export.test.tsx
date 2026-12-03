import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { factsText, formatDay } from "@/features/settings/logFormat";
import { dayStart } from "@/features/settings/logSelection";
import { LOG_FACTS, logRows, logServer } from "./msw/log";
import { server } from "./msw/server";
import { renderLogPage } from "./renderLogPage";

/** The page at `address` over `count` rows; `log` records what it asked and saved. */
async function openLog(address = "/settings/log", count = 3, facts = LOG_FACTS) {
  const log = logServer(logRows(count), { facts });
  server.use(...log.handlers);
  const user = renderLogPage(address);
  await screen.findByRole("table", { name: "The installation's log" });
  return { log, user };
}

/** The query of the Export link's address. */
function exportQuery(): URLSearchParams {
  const href = screen.getByRole("link", { name: "Export" }).getAttribute("href") ?? "";
  expect(href.startsWith("/api/v1/log/export?")).toBe(true);
  return new URL(href, "http://localhost").searchParams;
}

describe("what the log holds", () => {
  it("says how many rows, how far back, the ceiling and the build", async () => {
    await openLog();
    expect(
      screen.getByText(
        `The log holds 1,234 rows, back to ${formatDay(LOG_FACTS.oldest_ts ?? "")}, and keeps at most 500,000. Build 2334d0f1a2b3 2026-12-03.`,
      ),
    ).toBeInTheDocument();
  });

  it("says when the log is empty and the build carries no stamp", () => {
    expect(factsText({ ...LOG_FACTS, row_count: 0, oldest_ts: null, build: "unknown" })).toBe(
      "The log holds no rows yet and keeps at most 500,000. This build carries no stamp.",
    );
  });

  it("leaves the ceiling out when there is none", () => {
    const day = formatDay(LOG_FACTS.oldest_ts ?? "");
    expect(factsText({ ...LOG_FACTS, max_rows: 0 })).toBe(
      `The log holds 1,234 rows, back to ${day}. Build 2334d0f1a2b3 2026-12-03.`,
    );
    expect(factsText({ ...LOG_FACTS, row_count: 0, oldest_ts: null, max_rows: 0 })).toBe(
      "The log holds no rows yet. Build 2334d0f1a2b3 2026-12-03.",
    );
  });
});

describe("exporting the log", () => {
  it("downloads the rows the filters select, for a public report unless chosen otherwise", async () => {
    const { user } = await openLog("/settings/log?q=boom&outcome=error&from=2026-11-01&page=2");
    const link = screen.getByRole("link", { name: "Export" });
    expect(link).toHaveAttribute("download");
    let query = exportQuery();
    expect(query.get("q")).toBe("boom");
    expect(query.get("outcome")).toBe("error");
    expect(query.get("from")).toBe(dayStart("2026-11-01"));
    expect(query.get("form")).toBe("public");
    // The export is the selection, not the page: no paging and no order go with it.
    expect(query.has("offset")).toBe(false);
    expect(query.has("limit")).toBe(false);

    const publicForm = screen.getByRole("radio", { name: "For a public report" });
    expect(publicForm).toBeChecked();
    expect(publicForm).toHaveAccessibleDescription(/without the people's ids, the error texts/);

    const complete = screen.getByRole("radio", { name: "Complete" });
    await user.click(complete);
    query = exportQuery();
    expect(query.get("form")).toBe("full");
    expect(complete).toHaveAccessibleDescription(/with every field/);
    expect(screen.queryByText(/without the people's ids/)).not.toBeInTheDocument();
  });

  it("says ahead when the file will be cut", async () => {
    await openLog("/settings/log", 50_001);
    expect(
      screen.getByText(/The selection holds 50,001 rows\. The file stops at 50,000/),
    ).toBeInTheDocument();
  });

  it("says nothing of a cut when the selection fits", async () => {
    await openLog();
    expect(screen.queryByText(/The file stops at/)).not.toBeInTheDocument();
  });
});

describe("the days the log keeps", () => {
  it("saves a longer number at once", async () => {
    const { log, user } = await openLog();
    const days = await screen.findByLabelText("Days to keep");
    expect(days).toHaveValue(30);
    const asked = log.state.queries.length;

    await user.clear(days);
    await user.type(days, "90");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(log.state.saved).toEqual([90]));
    expect(await screen.findByText("The log keeps 90 days")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // What the log holds is read again, since its limit changed.
    await waitFor(() => expect(log.state.queries.length).toBeGreaterThan(asked));
  });

  it("asks before a shorter number, and saves nothing when cancelled", async () => {
    const { log, user } = await openLog();
    const days = await screen.findByLabelText("Days to keep");
    await user.clear(days);
    await user.type(days, "7");
    await user.click(screen.getByRole("button", { name: "Save" }));

    let dialog = await screen.findByRole("dialog", { name: "Keep the log for 7 days?" });
    expect(dialog).toHaveAccessibleDescription(
      "It keeps 30 days now. Rows older than 7 days are removed at the next cleaning and cannot be brought back.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(log.state.saved).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Save" }));
    dialog = await screen.findByRole("dialog", { name: "Keep the log for 7 days?" });
    await user.click(within(dialog).getByRole("button", { name: "Keep 7 days" }));
    await waitFor(() => expect(log.state.saved).toEqual([7]));
    await waitFor(() => expect(screen.getByLabelText("Days to keep")).toHaveValue(7));
  });

  it("says a number outside the limits under the field and sends nothing", async () => {
    const { log, user } = await openLog();
    const days = await screen.findByLabelText("Days to keep");
    await user.clear(days);
    await user.type(days, "4000");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(days).toHaveAttribute("aria-invalid", "true");
    expect(days).toHaveAccessibleDescription(
      /^Error: Enter a whole number of days from 1 to 3,650\./,
    );
    expect(log.state.saved).toEqual([]);
  });
});

describe("reporting a problem", () => {
  it("links to the project's page for a new issue and says what goes with a report", async () => {
    await openLog();
    const section = screen.getByRole("region", { name: "Report a problem" });
    const link = within(section).getByRole("link", { name: "Open a new issue" });
    expect(link).toHaveAttribute("href", "https://github.com/BitNomadAB/Tralala/issues/new/choose");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer noopener");
    expect(section).toHaveTextContent(
      /what happened, what you expected, the request id, the build named above and the file Export makes for a public report/,
    );
    expect(section).toHaveTextContent(/Nothing is sent from here/);
    expect(section).toHaveTextContent(/A security problem never goes in a public issue/);
  });
});
