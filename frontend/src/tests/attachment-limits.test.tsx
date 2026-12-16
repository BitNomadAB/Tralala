import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { TicketFiles } from "@/features/cards/TicketFiles";
import { attachmentHandlers } from "./msw/attachments";
import { CARD_ID } from "./msw/cards";
import { apiPath, ok } from "./msw/envelope";
import { BOARD_ID } from "./msw/loops";
import { ATTACHMENT_RULES, META } from "./msw/meta";
import { server } from "./msw/server";

const MIB = 1024 * 1024;

/** The Files section, with `/meta` answering the installation's attachment rules. */
async function renderFiles(rules: typeof ATTACHMENT_RULES) {
  const files = attachmentHandlers([]);
  server.use(
    http.get(apiPath("/meta"), () => ok({ ...META, attachments: rules })),
    ...files.handlers,
  );
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <TicketFiles boardId={BOARD_ID} cardId={CARD_ID} readOnly={false} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  const section = await screen.findByRole("region", { name: /^Files/ });
  return { files, section, user: userEvent.setup({ applyAccept: false }) };
}

function bigPdf(size: number): File {
  const file = new File(["%PDF"], "big.pdf", { type: "application/pdf" });
  Object.defineProperty(file, "size", { value: size });
  return file;
}

beforeEach(() => {
  document.cookie = "tralala_csrf=csrf-attach";
});

afterEach(() => {
  document.cookie = "tralala_csrf=; max-age=0";
});

describe("the attachment rules come from the server", () => {
  it("lets a 9 MiB file through when the server's limit is larger", async () => {
    const { files, section, user } = await renderFiles({
      ...ATTACHMENT_RULES,
      max_bytes: 16 * MIB,
    });
    expect(await within(section).findByText(/up to 16 MB each\./)).toBeInTheDocument();
    await user.upload(within(section).getByLabelText("Choose files to attach"), bigPdf(9 * MIB));
    await waitFor(() => expect(files.state.uploads).toHaveLength(1));
  });

  it("refuses a file above the server's limit and a type it does not list", async () => {
    const { files, section, user } = await renderFiles({
      max_bytes: 4 * MIB,
      types: { ".pdf": "application/pdf" },
    });
    expect(await within(section).findByText("PDF, up to 4 MB each.")).toBeInTheDocument();
    const picker = within(section).getByLabelText("Choose files to attach");
    expect(picker).toHaveAttribute("accept", ".pdf");
    await user.upload(picker, [bigPdf(5 * MIB), new File(["x"], "notes.txt")]);
    const uploads = within(section).getByRole("list", { name: "Uploads" });
    expect(uploads).toHaveTextContent("The file is 5.0 MB; the limit is 4.0 MB per file.");
    expect(uploads).toHaveTextContent("This type of file cannot be attached. Allowed: .pdf.");
    expect(files.state.uploads).toEqual([]);
  });
});
