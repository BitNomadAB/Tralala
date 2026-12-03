import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AnnouncerProvider } from "@/components/ui/announcer";
import { FindField } from "@/features/find/FindField";
import { announcer } from "./announcer";
import { LocationProbe } from "./LocationProbe";
import { apiPath, ok } from "./msw/envelope";
import {
  boardHit,
  directTicket,
  discussionHit,
  emptyFind,
  findHandler,
  ticketHit,
} from "./msw/find";
import { server } from "./msw/server";

function renderField() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <AnnouncerProvider>
        <MemoryRouter initialEntries={["/"]}>
          <FindField />
          <LocationProbe />
        </MemoryRouter>
      </AnnouncerProvider>
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  return { user, field: screen.getByRole("combobox", { name: "Search all boards" }) };
}

const FULL = {
  ...emptyFind("search"),
  direct: [
    directTicket(),
    directTicket({ type: "poc_decision", poc_key: "GL014-POC-002", title: "Debounce of 250 ms" }),
  ],
  discussions: [discussionHit({ reason: "on_ticket" })],
  discussions_truncated: true,
  tickets: [ticketHit()],
  board_count: 25,
  truncated: true,
};

describe("the search field in the header", () => {
  it("shows the hits in their groups, each row with its board, and says what was cut", async () => {
    server.use(findHandler(() => FULL).handler);
    const { user, field } = renderField();

    await user.type(field, "search");
    const list = await screen.findByRole("listbox", { name: "Search results" });

    const goTo = within(list).getByRole("group", { name: "Go to" });
    expect(
      within(goTo)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "GL014-SO03-001 The search field Ticket · Roadmap",
      "GL014-POC-002 Debounce of 250 ms POC decision · Roadmap",
    ]);
    const discussions = within(list).getByRole("group", {
      name: "Mentioned in discussions (first 1 shown)",
    });
    expect(within(discussions).getByRole("option")).toHaveTextContent(
      "Where does the field go Roadmap · Open · On the Ticket",
    );
    const tickets = within(list).getByRole("group", { name: "Mentioned in other Tickets" });
    expect(within(tickets).getByRole("option")).toHaveTextContent(
      "OP001-SO01-004 Point the search at the new route Operations · In the description",
    );
    expect(screen.getByText("Only the first 25 boards were searched.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-expanded", "true");
    expect(field).toHaveAttribute("aria-controls", list.id);
    await waitFor(() => expect(announcer()).toHaveTextContent("4 results"));
  });

  it("highlights the first row, moves over the groups with the arrows and opens with Enter", async () => {
    server.use(findHandler(() => FULL).handler);
    const { user, field } = renderField();

    await user.type(field, "search");
    const options = await screen.findAllByRole("option");
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    expect(field).toHaveAttribute("aria-activedescendant", options[0]?.id);

    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(options[3]).toHaveAttribute("aria-selected", "true");
    expect(field).toHaveAttribute("aria-activedescendant", options[3]?.id);
    await user.keyboard("{ArrowUp}{ArrowUp}");
    expect(options[1]).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{Enter}");
    expect(screen.getByLabelText("Location")).toHaveTextContent("/boards/board-1/loops/loop-1");
    expect(screen.getByLabelText("Query")).toHaveTextContent("?tab=decisions");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(field).toHaveValue("");
  });

  it("opens a row on a press", async () => {
    server.use(findHandler(() => FULL).handler);
    const { user, field } = renderField();

    await user.type(field, "search");
    await user.click(await screen.findByRole("option", { name: /Point the search/ }));
    expect(screen.getByLabelText("Location")).toHaveTextContent(
      "/boards/board-2/loops/loop-2/tickets/card-2",
    );
  });

  it("closes the list with Escape, and a second Escape clears the text", async () => {
    server.use(findHandler(() => FULL).handler);
    const { user, field } = renderField();

    await user.type(field, "search");
    await screen.findByRole("listbox");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(field).toHaveAttribute("aria-expanded", "false");
    expect(field).toHaveValue("search");

    await user.keyboard("{ArrowDown}");
    expect(await screen.findByRole("listbox")).toBeInTheDocument();
    await user.keyboard("{Escape}{Escape}");
    expect(field).toHaveValue("");
  });

  it("says No match when nothing is found", async () => {
    server.use(findHandler((query) => emptyFind(query)).handler);
    const { user, field } = renderField();

    await user.type(field, "nothing here");
    expect(await screen.findByText("No match")).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(field).toHaveAttribute("aria-expanded", "false");
  });

  it("asks nothing for one character and asks once for the last text typed", async () => {
    const find = findHandler((query) => emptyFind(query));
    server.use(find.handler);
    const { user, field } = renderField();

    await user.type(field, "a");
    expect(screen.queryByText("Searching…")).not.toBeInTheDocument();
    await user.type(field, "bc");
    await screen.findByText("No match");
    expect(find.asked).toEqual(["abc"]);
  });

  it("aborts the request for an older text when a newer one is asked", async () => {
    const asked: string[] = [];
    let first: Request | undefined;
    server.use(
      http.get(apiPath("/find"), async ({ request }) => {
        const query = new URL(request.url).searchParams.get("q") ?? "";
        asked.push(query);
        if (query === "ab") {
          first = request;
          // Never answered: only an abort ends it.
          await new Promise((settle) => {
            request.signal.addEventListener("abort", settle);
          });
        }
        return ok(emptyFind(query));
      }),
    );
    const { user, field } = renderField();

    await user.type(field, "ab");
    await waitFor(() => expect(asked).toEqual(["ab"]));
    await user.type(field, "c");
    await screen.findByText("No match");
    expect(asked).toEqual(["ab", "abc"]);
    expect(first?.signal.aborted).toBe(true);
  });

  it("opens nothing with Enter while the rows shown answer an earlier text", async () => {
    let answer: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      answer = resolve;
    });
    const asked: string[] = [];
    server.use(
      http.get(apiPath("/find"), async ({ request }) => {
        const text = new URL(request.url).searchParams.get("q") ?? "";
        asked.push(text);
        if (text !== "keys") return ok({ ...emptyFind(text), direct: [directTicket()] });
        // The newer text's answer waits until the test lets it come.
        await held;
        const hit = directTicket({ card_id: "card-9", title: "Rotate the keys" });
        return ok({ ...emptyFind(text), direct: [hit] });
      }),
    );
    const { user, field } = renderField();
    const location = screen.getByLabelText("Location");

    await user.type(field, "key");
    const older = await screen.findByRole("option", { name: /The search field/ });
    expect(older).toHaveAttribute("aria-selected", "true");

    await user.type(field, "s");
    await waitFor(() => expect(asked).toEqual(["key", "keys"]));
    // The older answer stays in view while the newer text is asked about, but nothing is marked.
    expect(screen.getByRole("option", { name: /The search field/ })).toHaveAttribute(
      "aria-selected",
      "false",
    );
    expect(field).not.toHaveAttribute("aria-activedescendant");
    await user.keyboard("{Enter}");
    expect(location).toHaveTextContent(/^\/$/);
    expect(field).toHaveValue("keys");

    answer();
    const newer = await screen.findByRole("option", { name: /Rotate the keys/ });
    await waitFor(() => expect(newer).toHaveAttribute("aria-selected", "true"));
    await user.keyboard("{Enter}");
    expect(location).toHaveTextContent("/boards/board-1/loops/loop-1/tickets/card-9");
  });

  it("lists the boards after Go to, opens one with Enter and says when more matched", async () => {
    const archived = boardHit({
      board_id: "board-4",
      board_name: "Old search",
      description: "",
      status: "archived",
    });
    server.use(
      findHandler(() => ({
        ...emptyFind("search"),
        direct: [directTicket()],
        boards: [boardHit(), archived],
        boards_truncated: true,
        tickets: [ticketHit()],
      })).handler,
    );
    const { user, field } = renderField();

    await user.type(field, "search");
    const list = await screen.findByRole("listbox", { name: "Search results" });
    expect(within(list).getAllByRole("group")).toHaveLength(3);
    const boards = within(list).getByRole("group", { name: "Boards (first 2 shown)" });
    expect(
      within(boards)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Search platform Where the search work is planned", "Old search Archived"]);
    const options = screen.getAllByRole("option");
    expect(options.map((option) => option.textContent.split(" ")[0])).toEqual([
      "GL014-SO03-001",
      "Search",
      "Old",
      "OP001-SO01-004",
    ]);
    await waitFor(() => expect(announcer()).toHaveTextContent("4 results"));

    await user.keyboard("{ArrowDown}");
    expect(options[1]).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");
    expect(screen.getByLabelText("Location")).toHaveTextContent("/boards/board-3");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(field).toHaveValue("");
  });

  it("opens an archived board on a press, and boards alone are not No match", async () => {
    const archived = boardHit({ board_id: "board-4", status: "archived" });
    server.use(findHandler(() => ({ ...emptyFind("old"), boards: [archived] })).handler);
    const { user, field } = renderField();

    await user.type(field, "old");
    const option = await screen.findByRole("option", { name: /Archived/ });
    expect(screen.queryByText("No match")).not.toBeInTheDocument();
    await waitFor(() => expect(announcer()).toHaveTextContent("1 result"));
    await user.click(option);
    expect(screen.getByLabelText("Location")).toHaveTextContent("/boards/board-4");
  });

  it("is opened by a button on a narrow screen", async () => {
    const { user, field } = renderField();
    const button = screen.getByRole("button", { name: "Open search" });
    expect(button).toHaveAttribute("aria-expanded", "false");

    await user.click(button);
    expect(field).toHaveFocus();
    expect(button).toHaveAttribute("aria-expanded", "true");
  });
});
