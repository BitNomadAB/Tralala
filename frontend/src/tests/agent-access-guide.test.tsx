import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AgentAccessGuide } from "@/features/settings/AgentAccessGuide";

/** The guide opened, as a person reads it after pressing its summary. */
async function openGuide(token?: string) {
  const onCopy = vi.fn<(command: string) => void>();
  render(<AgentAccessGuide token={token} onCopy={onCopy} />);
  const user = userEvent.setup();
  const summary = screen.getByText("How do I connect my computer?");
  await user.click(summary);
  return {
    user,
    onCopy,
    guide: summary.closest("details"),
    command: screen.getByRole("group", { name: "Code block" }),
  };
}

/** The numbered step that opens with `title`. */
function step(title: string) {
  return screen.getByText(title).closest("li");
}

describe("the guide for connecting a computer", () => {
  it("shows the Claude Code command with the address and the key as placeholders", async () => {
    const { command } = await openGuide();
    expect(command).toHaveTextContent(
      'claude mcp add --transport http tralala https://<Your URL>/mcp --header "Authorization: Bearer <your-token>"',
    );
    expect(step("Add Tralala to Claude Code.")).toHaveTextContent(
      "run this command with https://<Your URL> replaced by the address you use to open Tralala and <your-token> by the token:",
    );
  });

  it("explains new and edited permissions and refreshing the client", async () => {
    await openGuide();
    const create = step("Create the key for this machine.");
    expect(create).toHaveTextContent("All available permissions start selected");
    expect(create).toHaveTextContent("Deselect all");
    expect(create).toHaveTextContent("Select all");
    expect(create).toHaveTextContent("Fasttrack");
    expect(step("Check that it works.")).toHaveTextContent("Refresh tools/list or reconnect");
  });

  it("copies exactly the command it shows", async () => {
    const { user, onCopy, command } = await openGuide();
    await user.click(screen.getByRole("button", { name: "Copy this command" }));
    expect(onCopy).toHaveBeenCalledTimes(1);
    expect(onCopy).toHaveBeenCalledWith(command.textContent);
  });

  it("fills in a token it was given, and copies that", async () => {
    const { user, onCopy, command } = await openGuide("trl_issued_123");
    expect(command).toHaveTextContent('--header "Authorization: Bearer trl_issued_123"');
    expect(step("Add Tralala to Claude Code.")).not.toHaveTextContent("<your-token>");
    await user.click(screen.getByRole("button", { name: "Copy this command" }));
    expect(onCopy).toHaveBeenCalledWith(command.textContent);
  });

  it("says that both revisions connect, names Codex and no longer points at VS Code", async () => {
    const { guide } = await openGuide();
    const add = step("Add Tralala to Claude Code.");
    expect(add).toHaveTextContent(
      "Tralala speaks MCP 2026-07-28 and the older 2025-06-18 of the Model Context Protocol on the same address, so an agent that speaks either connects.",
    );
    expect(add).toHaveTextContent(
      "Codex takes the same address in ~/.codex/config.toml, with the token in an environment variable;",
    );
    expect(guide).toHaveTextContent(
      "The endpoint is <Your URL>/mcp and speaks MCP 2026-07-28 and 2025-06-18;",
    );
    expect(guide).not.toHaveTextContent(/VS Code|mcp\.json|"servers"|alone|no older|2\.1\.274/);
  });

  it("gives any other MCP client the three values, with no format and no OAuth", async () => {
    const { guide } = await openGuide();
    const block = screen.getByText("Any other MCP client").parentElement;
    expect(block).toHaveTextContent("Address: https://<Your URL>/mcp");
    expect(block).toHaveTextContent("Transport: Streamable HTTP");
    expect(block).toHaveTextContent("Header: Authorization: Bearer <your-token>");
    expect(block).toHaveTextContent(
      "The file and the field names these go into are the client's own,",
    );
    expect(block).toHaveTextContent("Tralala has no OAuth sign-in to turn on");
    expect(block).toHaveTextContent(
      "An AI client that reads <Your URL>/llms.txt is told the same.",
    );
    expect(guide).not.toHaveTextContent("another client takes the same address");
    expect(guide).not.toHaveTextContent(/https?:\/\/(?!<Your URL>)/);
  });

  it("puts a token it was given in the header for any other client", async () => {
    await openGuide("trl_issued_123");
    const block = screen.getByText("Any other MCP client").parentElement;
    expect(block).toHaveTextContent("Header: Authorization: Bearer trl_issued_123");
    expect(block).not.toHaveTextContent("<your-token>");
  });

  it("says what 401 and 403 mean, and that a missing scope is an error in the answer", async () => {
    await openGuide();
    const check = step("Check that it works.");
    expect(check).toHaveTextContent("401 means the token is wrong, revoked or expired;");
    expect(check).toHaveTextContent(
      "400 with -32022 means the client named an MCP version that Tralala does not speak;",
    );
    expect(check).toHaveTextContent(
      "403 means the request carried an Origin header that Tralala does not trust.",
    );
    expect(check).toHaveTextContent(
      "a call to one comes back with the error Missing required scope: … in its answer, not with a 403.",
    );
    expect(check).not.toHaveTextContent("missing a scope");
  });
});
